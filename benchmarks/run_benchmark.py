import gc
import re
import subprocess
import time

from apps import config
from tabulate import tabulate

_HOST, _PORT = config.HOST.removeprefix('http://').rsplit(':', maxsplit=1)

_ASYNC_ENDPOINT = ('/async/users/', 'POST', 'payload.json')
_SYNC_ENDPOINT = ('/sync/users/', 'POST', 'payload.json')

_MODE_COMMANDS = {
    'async': (
        'gunicorn',
        '{target}',
        '--workers',
        str(config.WORKERS),
        '--worker-class',
        'uvicorn_worker.UvicornWorker',
        '--bind',
        f'{_HOST}:{_PORT}',
    ),
    'sync': (
        'gunicorn',
        '{target}',
        '--workers',
        str(config.WORKERS),
        '--threads',
        str(config.THREADS),
        '--bind',
        f'{_HOST}:{_PORT}',
    ),
    'rsgi': (
        'granian',
        '--interface',
        'rsgi',
        '--host',
        _HOST,
        '--port',
        _PORT,
        '--workers',
        str(config.WORKERS),
        '{target}',
    ),
    'asgi-granian': (
        'granian',
        '--interface',
        'asginl',
        '--host',
        _HOST,
        '--port',
        _PORT,
        '--workers',
        str(config.WORKERS),
        '{target}',
    ),
}

#: Report groups, in print order, keyed by server stack.
_MODE_STACKS = {
    'async': 'gunicorn+uvicorn',
    'sync': 'gunicorn',
    'asgi-granian': 'granian',
    'rsgi': 'granian',
}

_STACK_ORDER = tuple(dict.fromkeys(_MODE_STACKS.values()))

_APPS = {
    'dmr': {
        'async': ('apps.dmr:async_app', _ASYNC_ENDPOINT),
        'sync': ('apps.dmr:sync_app', _SYNC_ENDPOINT),
        'asgi-granian': ('apps.dmr:async_app', _ASYNC_ENDPOINT),
        'rsgi': ('apps.rsgi:application', _ASYNC_ENDPOINT),
    },
    'fastapi': {
        'async': ('apps.fastapi:async_app', _ASYNC_ENDPOINT),
        'asgi-granian': ('apps.fastapi:async_app', _ASYNC_ENDPOINT),
    },
    'drf': {
        'sync': ('apps.drf:sync_app', _SYNC_ENDPOINT),
    },
    'ninja': {
        'async': ('apps.ninja:async_app', _ASYNC_ENDPOINT),
        'sync': ('apps.ninja:sync_app', _SYNC_ENDPOINT),
    },
}

_Endpoint = tuple[str, str, str]


def _run_app(app: str, mode: str) -> subprocess.Popen[bytes]:
    target = _APPS[app][mode][0]
    command = [part.format(target=target) for part in _MODE_COMMANDS[mode]]
    return subprocess.Popen(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )


def _request_command(endpoint: _Endpoint) -> list[str]:
    return [
        'curl',
        '--silent',
        '--show-error',
        '--output',
        '/dev/null',
        '--write-out',
        '%{http_code}',
        '--request',
        endpoint[1],
        '--data-binary',
        f'@{endpoint[2]}',
        '--header',
        'Content-Type: application/json',
        config.HOST + endpoint[0],
    ]


def _wait_for_app(
    app: str,
    process: subprocess.Popen[bytes],
    endpoint: _Endpoint,
) -> None:
    for _ in range(100):
        return_code = process.poll()
        if return_code is not None:
            raise RuntimeError(f'{app} exited with code {return_code}')

        response = subprocess.run(
            _request_command(endpoint),
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if response.returncode == 0 and response.stdout.startswith('2'):
            return
        time.sleep(0.1)

    raise RuntimeError(f'{app} did not become ready')


def _run_bench(endpoint: _Endpoint) -> tuple[float, float]:
    command = [
        'hey',
        '-c',
        str(config.CONCURRENCY),
        '-t',
        '60',
        '-z',
        f'{config.DURATION_SECONDS}s',
        '-T',
        'application/json',
        '-m',
        endpoint[1],
        '-D',
        endpoint[2],
        config.HOST + endpoint[0],
    ]
    print(' '.join(command))
    process = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        timeout=max(100, config.DURATION_SECONDS + 30),
    )
    if process.returncode != 0:
        raise RuntimeError(
            f'hey failed with code {process.returncode}: '
            f'{process.stdout}\n{process.stderr}',
        )

    output = process.stdout
    statuses = re.findall(r'\[(\d{3})\]\s+(\d+) responses', output)
    if (
        not statuses
        or any(not 200 <= int(status) < 300 for status, _ in statuses)
        or 'Error distribution:' in output
    ):
        raise RuntimeError(f'hey reported non-2xx responses: {output}')
    rps = re.search(r'Requests/sec:\s+([\d.]+)', output)
    average = re.search(r'Average:\s+([\d.]+) secs', output)
    if rps is None or average is None:
        raise RuntimeError(f'could not parse hey output: {output}')
    return float(rps.group(1)), 1000 * float(average.group(1))


def _stop_app(process: subprocess.Popen[bytes]) -> None:
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def run_benchmark() -> None:
    timings: dict[str, list[list[str | float]]] = {
        stack: [] for stack in _STACK_ORDER
    }
    for app, modes in _APPS.items():
        for mode, (_target, endpoint) in modes.items():
            print(f'Starting {app} {mode=}')
            process = _run_app(app, mode)
            try:
                _wait_for_app(app, process, endpoint)
                print(f'Benching {app} {mode=}')
                rps, tpr = _run_bench(endpoint)
                print((rps, tpr))
                timings[_MODE_STACKS[mode]].append([app, mode, rps, tpr])
            finally:
                _stop_app(process)
            gc.collect()

    for stack in _STACK_ORDER:
        print(f'\n=== {stack} ===')
        print(
            tabulate(
                sorted(
                    timings[stack],
                    key=lambda row: (
                        list(_MODE_STACKS).index(row[1]),
                        row[0],
                    ),
                ),
                ['framework', 'mode', 'rps', 'tpr ms'],
                tablefmt='github',
            ),
        )


if __name__ == '__main__':
    run_benchmark()
