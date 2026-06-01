"""
Description:
Stress test for MoreLogin CDP browser automation.
Runs N concurrent tasks, each creating a profile, starting browser, connecting via CDP,
taking a screenshot, then cleaning up. Reports success/failure statistics.

Usage:
    python stress_test_cdp.py
"""
import random
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

import asyncio
from playwright.async_api import async_playwright, Playwright
import traceback

# ==================== Configuration ====================
APPID = '1606746458587128'
SECRETKEY = '29d7c664af4f4963af67c4bb22a74d75'
BASEURL = 'http://192.168.226.131:6873'

CDP_HOST = '192.168.226.131'
# SSH config for remote socat
SSH_USER = 'kxc'
SSH_HOST = CDP_HOST
SSH_PORT = 22
SSH_PASSWORD = 'root'
SSH_KEY_PATH = ''

# Stress test config
CONCURRENCY = 4   # Number of concurrent threads/workers
TOTAL_RUNS = 100   # Total number of task executions


# ==================== SSH & Socat ====================
# send web-request with POST
def postRequest(url, data, headers):
    headers['Content-Type'] = 'application/json'
    return requests.post(url, json=data, headers=headers) # .json()

# send web-request with GET
def getRequest(url, headers):
    return requests.get(url, headers=headers) # .json()

def start_socat_forward(task_id, original_port):
    """Start socat port forwarding on remote server. Returns (forward_port, remote_pid)."""
    # Use a random high port to avoid collisions between concurrent tasks
    forward_port = random.randint(50000, 60000)
    remote_cmd = (
        f'nohup socat TCP-LISTEN:{forward_port},fork,reuseaddr,bind=0.0.0.0 '
        f'TCP:127.0.0.1:{original_port} >/dev/null 2>&1 & echo $!'
    )

    try:
        output = _ssh_exec(remote_cmd)
        print(f'[Task {task_id}] socat result, output: {output}')
        if output is None:
            return int(original_port), None

        remote_pid = output.strip()
        if not remote_pid.isdigit():
            return int(original_port), None

        return forward_port, remote_pid
    except Exception as e:
        print(f'[socat] Error: {e}')
        return int(original_port), None


def stop_socat_forward(remote_pid):
    """Stop socat port forwarding by killing remote process."""
    if remote_pid is None:
        return
    remote_cmd = f'kill {remote_pid} 2>/dev/null; sleep 0.5; kill -9 {remote_pid} 2>/dev/null; echo done'
    try:
        _ssh_exec(remote_cmd)
    except Exception:
        pass


def _ssh_exec(remote_cmd):
    """Execute command on remote server via SSH (paramiko preferred)."""
    try:
        import paramiko
        return _ssh_exec_paramiko(remote_cmd)
    except ImportError:
        pass
    return _ssh_exec_system(remote_cmd)


def _ssh_exec_paramiko(remote_cmd):
    import paramiko
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    connect_kwargs = {
        'hostname': SSH_HOST,
        'port': SSH_PORT,
        'username': SSH_USER,
        'timeout': 10,
    }
    if SSH_KEY_PATH:
        connect_kwargs['key_filename'] = SSH_KEY_PATH
    elif SSH_PASSWORD:
        connect_kwargs['password'] = SSH_PASSWORD

    try:
        client.connect(**connect_kwargs)
        stdin, stdout, stderr = client.exec_command(remote_cmd, timeout=15)
        output = stdout.read().decode('utf-8')
        return output
    finally:
        client.close()



def _ssh_exec_system(remote_cmd):
    ssh_cmd = [
        'ssh', '-o', 'StrictHostKeyChecking=no', '-o', 'ConnectTimeout=10',
        '-p', str(SSH_PORT),
    ]
    if SSH_KEY_PATH:
        ssh_cmd += ['-i', SSH_KEY_PATH]
    ssh_cmd += [f'{SSH_USER}@{SSH_HOST}', remote_cmd]

    result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=15)
    if result.returncode != 0:
        return None
    return result.stdout


# ==================== MoreLogin API ====================

def create_profile(max_retries=5):
    """Create a browser profile with retry on failure, return envId."""
    requestPath = '/api/v1/env/create'
    data = {
        "containerName": "test",
        "asDynamicType": 2,
        "type": "linux",
        "proxyTypeName": "不使用代理"
    }

    for attempt in range(max_retries):
        headers = {'Content-Type': 'application/json'}
        response = postRequest(BASEURL + requestPath, data, headers=headers).json()
        print(f"create profile response: {response}")

        if response['code'] == 0:
            result = response["data"]["containerCode"]
            if result:
                return result

        # Exponential backoff with jitter before retry
        if attempt < max_retries - 1:
            wait_time = (2 ** attempt) + random.uniform(0.5, 1.5)
            print(f"[create_profile] Attempt {attempt + 1} failed (status={response['code']}), retrying in {wait_time:.1f}s...")
            time.sleep(wait_time)

    return None

def clean_cache_profile(containerCode: str, max_retries: object = 5) -> Any | None:

    """Delete a browser profile."""
    requestPath = '/api/v1/cache/clear'
    data = {
        "browserOauths": [containerCode],
    "localStorage ": True,
    "indexedDB": True,
    "cookie": True,
    "extension": True,
    "extensionFile": True
    }
    headers = {'Content-Type': 'application/json'}
    for attempt in range(max_retries):
        response = postRequest(BASEURL + requestPath, data, headers).json()
        print("delete profile local cache response: ", response)

        if response['code'] == 0:
            result = response["data"]
            if result:
                return result

        # Exponential backoff with jitter before retry
        if attempt < max_retries - 1:
            wait_time = (2 ** attempt) + random.uniform(0.5, 1.5)
            print(
                f"[delete_profile] Attempt {attempt + 1} failed (status={response['code']}), retrying in {wait_time:.1f}s...")
            time.sleep(wait_time)


def delete_profile(containerCode: str, max_retries=5):
    """Delete a browser profile."""
    requestPath = '/api/v1/env/del'
    data = {"containerCodes": [containerCode]}

    headers = {'Content-Type': 'application/json'}
    for attempt in range(max_retries):
        response = postRequest(BASEURL + requestPath, data, headers).json()
        print("delete profile response: ", response)

        if response['code'] == 0:
            result = response["data"]
            if result:
                return result

        # Exponential backoff with jitter before retry
        if attempt < max_retries - 1:
            wait_time = (2 ** attempt) + random.uniform(0.5, 1.5)
            print(
                f"[delete_profile] Attempt {attempt + 1} failed (status={response['code']}), retrying in {wait_time:.1f}s...")
            time.sleep(wait_time)
    return None


async def start_env(containerCode):
    """Start browser profile, return (cdpUrl, port)."""
    requestPath = BASEURL + '/api/v1/browser/start'
    data = {'containerCode': containerCode, 'uniqueId': '', 'isWebDriverReadOnlyMode': False, "args": ["--disable-gpu","--no-sandbox"]}

    response = postRequest(requestPath, data, {}).json()
    print("start profile response: ", response)
    if response['code'] != 0:
        raise RuntimeError(f"Failed to start profile: {response.get('msg', 'unknown error')}")

    port = response['data']['debuggingPort']
    cdpUrl = f'http://{CDP_HOST}:{port}'
    return cdpUrl, port


async def stop_env(containerCode):
    """Stop browser profile."""
    requestPath = '/api/v1/browser/stop'
    data = {'containerCode': containerCode}
    response = postRequest(BASEURL + requestPath, data, {}).json()
    print("stop profile response: ", response)
    return response['code'] != -1


# ==================== Single Task ====================

async def run_single_task(task_id, playwright):
    """
    Run a single stress test task:
    1. Create profile
    2. Start profile
    3. Setup socat forwarding
    4. Connect CDP & take screenshot
    5. Cleanup (stop socat, close profile, delete profile)

    Returns: (success: bool, error_msg: str or None)
    """
    containerCode = None
    remote_pid = None
    screenshot_path = None

    try:
        # Step 1: Create profile
        containerCode = create_profile()
        if not containerCode:
            return False, "Failed to create profile"
        print(f'[Task {task_id}] Profile created: {containerCode}')

        # Step 2: Start profile
        cdpUrl, original_port = await start_env(containerCode)
        print(f'[Task {task_id}] Env started, port: {original_port}')

        # Step 3: Setup socat
        forward_port, remote_pid = start_socat_forward(task_id, original_port)
        await asyncio.sleep(3)  # Give socat more time to be ready

        if remote_pid is not None:
            cdpUrl_final = f'http://{CDP_HOST}:{forward_port}'
        else:
            cdpUrl_final = cdpUrl

        browser = None
        for attempt in range(5):
            try:
                browser = await playwright.chromium.connect_over_cdp(cdpUrl_final, timeout=30000)
                break
            except Exception as e:
                if attempt < 4:
                    print(f'[Task {task_id}] CDP connect attempt {attempt + 1} failed, retrying...')
                    await asyncio.sleep(3 + attempt)
                else:
                    raise

        # Step 4: Connect CDP and operate
        defaultContext = browser.contexts[0]

        page = await defaultContext.new_page()
        await page.goto('https://www.google.com', timeout=60000)
        await page.wait_for_load_state('load', timeout=60000)

        # Take screenshot
        screenshot_dir = Path(__file__).resolve().parent / 'screenshots'
        screenshot_dir.mkdir(parents=True, exist_ok=True)
        screenshot_path = screenshot_dir / f"stress_task{task_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        await page.screenshot(path=str(screenshot_path), full_page=True, timeout=60000)
        print(f'[Task {task_id}] Screenshot saved: {screenshot_path}')

        await page.close()
        await browser.close()

        print(f'[Task {task_id}] SUCCESS')
        return True, None

    except Exception as e:
        error_msg = traceback.format_exc()
        print(f'[Task {task_id}] FAILED: {e}')
        return False, error_msg

    finally:
        # Cleanup: stop socat
        stop_socat_forward(remote_pid)

        # Cleanup: close profile
        if containerCode:
            try:
                await stop_env(containerCode)
            except Exception:
                pass

        # Cleanup: delete profile
        if containerCode:
            try:
                await asyncio.sleep(1)
                clean_cache_profile(containerCode)
                print(f'[Task {task_id}] Profile deleted: {containerCode}')
            except Exception:
                pass
            try:
                await asyncio.sleep(1)
                delete_profile(containerCode)
                print(f'[Task {task_id}] Profile deleted: {containerCode}')
            except Exception:
                pass

        # Cleanup: delete screenshot if task succeeded
        if screenshot_path and screenshot_path.exists():
            try:
                screenshot_path.unlink()
                print(f'[Task {task_id}] Screenshot deleted (success, no need to keep)')
            except Exception:
                pass


# ==================== Main ====================

async def main():
    print("=" * 60)
    print(f"  MoreLogin CDP Stress Test")
    print(f"  Concurrency: {CONCURRENCY} threads")
    print(f"  Total runs:  {TOTAL_RUNS}")
    print(f"  Target: {CDP_HOST}")
    print("=" * 60)
    print()

    start_time = time.time()
    
    # Shared counters (thread-safe via asyncio)
    results = []  # list of (task_id, success, error_msg)
    semaphore = asyncio.Semaphore(CONCURRENCY)

    async def worker(task_id, playwright):
        """Worker that respects concurrency limit."""
        async with semaphore:
            success, error_msg = await run_single_task(task_id, playwright)
            results.append((task_id, success, error_msg))

    async with async_playwright() as playwright:
        # Launch all 100 tasks, but only CONCURRENCY run at a time
        tasks = [
            worker(i + 1, playwright)
            for i in range(TOTAL_RUNS)
        ]
        await asyncio.gather(*tasks)

    elapsed = time.time() - start_time

    # Statistics
    success_count = sum(1 for _, success, _ in results if success)
    failure_count = sum(1 for _, success, _ in results if not success)

    print()
    print("=" * 60)
    print(f"  Stress Test Results")
    print("=" * 60)
    print(f"  Total runs:     {TOTAL_RUNS}")
    print(f"  Concurrency:    {CONCURRENCY}")
    print(f"  Succeeded:      {success_count}")
    print(f"  Failed:         {failure_count}")
    print(f"  Success rate:   {success_count / TOTAL_RUNS * 100:.1f}%")
    print(f"  Total time:     {elapsed:.2f}s")
    print(f"  Avg time/task:  {elapsed / TOTAL_RUNS:.2f}s (sequential equivalent)")
    print(f"  Throughput:     {TOTAL_RUNS / elapsed:.2f} tasks/s")
    print("=" * 60)

    # Print failure details
    if failure_count > 0:
        print()
        print("  Failed task details:")
        print("-" * 60)
        for task_id, success, error_msg in results:
            if not success:
                print(f"  [Task {task_id}] {error_msg[:200] if error_msg else 'Unknown error'}")
                print()

if __name__ == '__main__':
    asyncio.run(main())
