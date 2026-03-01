#!/usr/bin/env python3
"""
Dida365 Open API CLI - Task management operations.

Usage: python3 scripts/dida_api.py <command> [options]

All output is JSON for programmatic consumption.
Token from DIDA_ACCESS_TOKEN env var or .env in current directory.
"""

import warnings
warnings.filterwarnings('ignore', message='urllib3 v2 only supports OpenSSL')

import argparse
import json
import os
import re
import sys
import time
import requests
from collections import deque
from datetime import datetime
from pathlib import Path


API_BASE = 'https://api.dida365.com/open/v1'
ATTACHMENT_API_BASE = 'https://api.dida365.com/api/v1/attachment'
PRIORITY_MAP = {0: '', 1: '低', 3: '中', 5: '高'}


# ── Rate Limiting & Retry ─────────────────────────────────
# Dida365 API limit: 100 requests / 60 seconds

_req_times = deque()
_RATE_LIMIT = 100
_RATE_WINDOW = 60
_MAX_RETRIES = 3
_BACKOFF_BASE = 2
_RATE_LIMIT_WAIT = 10


def _warn(msg):
    """Warning to stderr (preserves stdout JSON format)."""
    print(json.dumps({'warning': msg}, ensure_ascii=False), file=sys.stderr)


def _throttle():
    """Sliding window rate limiting."""
    now = time.time()
    while _req_times and _req_times[0] < now - _RATE_WINDOW:
        _req_times.popleft()
    if len(_req_times) >= _RATE_LIMIT:
        sleep_for = _req_times[0] - (now - _RATE_WINDOW) + 0.5
        if sleep_for > 0:
            _warn(f'Approaching rate limit, waiting {sleep_for:.1f}s')
            time.sleep(sleep_for)
    _req_times.append(time.time())


def _is_rate_limited(resp):
    if resp.status_code == 429:
        return True
    if 'exceed_query_limit' in resp.text:
        return True
    return False


def _request(method, url, **kwargs):
    """HTTP request with rate limiting and exponential backoff retry."""
    last_resp = None
    kwargs.setdefault('timeout', 30)
    for attempt in range(_MAX_RETRIES + 1):
        _throttle()
        try:
            last_resp = requests.request(method, url, **kwargs)
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
            if attempt >= _MAX_RETRIES:
                raise
            wait = _BACKOFF_BASE ** (attempt + 1)
            _warn(f'Connection failed, retrying in {wait}s ({attempt + 1}/{_MAX_RETRIES})')
            time.sleep(wait)
            continue

        if _is_rate_limited(last_resp):
            if attempt >= _MAX_RETRIES:
                return last_resp
            wait = _RATE_LIMIT_WAIT if 'exceed_query_limit' in last_resp.text else _BACKOFF_BASE ** (attempt + 1)
            _warn(f'Rate limited, retrying in {wait}s ({attempt + 1}/{_MAX_RETRIES})')
            time.sleep(wait)
            continue

        return last_resp

    return last_resp


# Default download directory for attachments
ATTACHMENT_DOWNLOAD_DIR = Path.cwd() / 'attachments'


def _load_env():
    env_path = Path.cwd() / '.env'
    if not env_path.exists():
        return
    with open(env_path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                key, value = line.split('=', 1)
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                    value = value[1:-1]
                os.environ.setdefault(key.strip(), value)


_load_env()


def _token():
    t = os.environ.get('DIDA_ACCESS_TOKEN')
    if not t:
        _err('DIDA_ACCESS_TOKEN not set. Add to .env or export it.')
    return t


def _session_token():
    """Get web session token for attachment downloads."""
    t = os.environ.get('DIDA_SESSION_TOKEN')
    if not t:
        _err('DIDA_SESSION_TOKEN not set. Add to .env (get from browser cookie "t").')
    return t


def _headers():
    return {
        'Authorization': f'Bearer {_token()}',
        'Content-Type': 'application/json',
    }


def _ok(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0)


def _err(msg, status=None, body=None):
    e = {'error': msg}
    if status:
        e['status_code'] = status
    if body:
        e['response'] = body
    print(json.dumps(e, ensure_ascii=False, indent=2), file=sys.stderr)
    sys.exit(1)


def _get(path):
    r = _request('GET', f'{API_BASE}{path}', headers=_headers())
    if not r.ok:
        _err(f'GET {path} failed', r.status_code, r.text)
    return r.json()


def _get_safe(path):
    try:
        r = _request('GET', f'{API_BASE}{path}', headers=_headers())
    except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
        return None
    if not r.ok:
        return None
    return r.json()


def _post(path, data=None):
    r = _request('POST', f'{API_BASE}{path}', json=data, headers=_headers())
    if not r.ok:
        _err(f'POST {path} failed', r.status_code, r.text)
    return r.json() if r.content else {}


def _post_safe(path, data=None):
    r = _request('POST', f'{API_BASE}{path}', json=data, headers=_headers())
    if not r.ok:
        raise RuntimeError(f'POST {path} failed: {r.status_code} {r.text}')
    return r.json() if r.content else {}


def _delete(path):
    r = _request('DELETE', f'{API_BASE}{path}', headers=_headers())
    if not r.ok:
        _err(f'DELETE {path} failed', r.status_code, r.text)


# ── Commands ──────────────────────────────────────────────

def cmd_projects(args):
    _ok(_get('/project'))


def cmd_project(args):
    _ok(_get(f'/project/{args.project_id}'))


def cmd_project_data(args):
    _ok(_get(f'/project/{args.project_id}/data'))


def cmd_tasks(args):
    data = _get(f'/project/{args.project_id}/data')
    _ok(data.get('tasks', []))


def cmd_inbox(args):
    inbox_id = os.environ.get('DIDA_INBOX_PROJECT_ID', 'inbox')
    data = _get(f'/project/{inbox_id}/data')
    _ok({
        'project_id': inbox_id,
        'project_name': data.get('project', {}).get('name', '收集箱'),
        'tasks': data.get('tasks', []),
    })


def cmd_task(args):
    _ok(_get(f'/project/{args.project_id}/task/{args.task_id}'))


def cmd_create(args):
    body = {'title': args.title, 'projectId': args.project_id}
    if args.content:
        body['content'] = args.content
    if args.priority is not None:
        body['priority'] = args.priority
    if args.due_date:
        body['dueDate'] = args.due_date
    if args.tags:
        body['tags'] = [t.strip() for t in args.tags.split(',')]
    _ok(_post('/task', body))


def cmd_update(args):
    task = _get(f'/project/{args.project_id}/task/{args.task_id}')
    body = {
        'id': args.task_id,
        'projectId': args.project_id,
        'title': args.title if args.title else task.get('title', ''),
        'startDate': task.get('startDate'),
        'dueDate': task.get('dueDate'),
        'isAllDay': task.get('isAllDay', True),
        'timeZone': task.get('timeZone', 'Asia/Shanghai'),
    }
    if args.content:
        body['content'] = args.content
    if args.priority is not None:
        body['priority'] = args.priority
    if args.due_date:
        body['dueDate'] = args.due_date
    if args.tags is not None:
        body['tags'] = [t.strip() for t in args.tags.split(',') if t.strip()] if args.tags else []
    body = {k: v for k, v in body.items() if v is not None}
    _ok(_post(f'/task/{args.task_id}', body))


def cmd_move(args):
    task = _get(f'/project/{args.from_project}/task/{args.task_id}')
    body = {
        'id': args.task_id,
        'projectId': args.to_project,
        'title': task.get('title', ''),
    }
    _ok(_post(f'/task/{args.task_id}', body))


def cmd_complete(args):
    _post(f'/project/{args.project_id}/task/{args.task_id}/complete')
    _ok({'status': 'completed', 'task_id': args.task_id})


def cmd_delete(args):
    _delete(f'/project/{args.project_id}/task/{args.task_id}')
    _ok({'status': 'deleted', 'task_id': args.task_id})


def cmd_add_tag(args):
    task = _get(f'/project/{args.project_id}/task/{args.task_id}')
    tags = list(task.get('tags', []))
    if args.tag not in tags:
        tags.append(args.tag)
    body = {
        'id': args.task_id,
        'projectId': args.project_id,
        'title': task.get('title', ''),
        'tags': tags,
        'startDate': task.get('startDate'),
        'dueDate': task.get('dueDate'),
        'isAllDay': task.get('isAllDay', True),
        'timeZone': task.get('timeZone', 'Asia/Shanghai'),
    }
    body = {k: v for k, v in body.items() if v is not None}
    _ok(_post(f'/task/{args.task_id}', body))


def cmd_remove_tag(args):
    task = _get(f'/project/{args.project_id}/task/{args.task_id}')
    tags = [t for t in task.get('tags', []) if t != args.tag]
    body = {
        'id': args.task_id,
        'projectId': args.project_id,
        'title': task.get('title', ''),
        'tags': tags,
        'startDate': task.get('startDate'),
        'dueDate': task.get('dueDate'),
        'isAllDay': task.get('isAllDay', True),
        'timeZone': task.get('timeZone', 'Asia/Shanghai'),
    }
    body = {k: v for k, v in body.items() if v is not None}
    _ok(_post(f'/task/{args.task_id}', body))


def cmd_set_allday(args):
    task = _get(f'/project/{args.project_id}/task/{args.task_id}')
    body = {
        'id': args.task_id,
        'projectId': args.project_id,
        'title': task.get('title', ''),
        'startDate': task.get('startDate'),
        'dueDate': task.get('dueDate'),
        'isAllDay': True,
        'timeZone': task.get('timeZone', 'Asia/Shanghai'),
        'tags': task.get('tags', []),
        'content': task.get('content', ''),
    }
    body = {k: v for k, v in body.items() if v is not None}
    _ok(_post(f'/task/{args.task_id}', body))


def cmd_create_project(args):
    body = {'name': args.name}
    if args.color:
        body['color'] = args.color
    if args.view_mode:
        body['viewMode'] = args.view_mode
    if args.kind:
        body['kind'] = args.kind
    _ok(_post('/project', body))


def cmd_delete_project(args):
    _delete(f'/project/{args.project_id}')
    _ok({'status': 'deleted', 'project_id': args.project_id})


def cmd_fetch(args):
    """Fetch tasks from a project → inbox batch + archive."""
    project_id = args.project_id or os.environ.get('DIDA_INBOX_PROJECT_ID', 'inbox')
    skip_tag = args.skip_tag

    data = _get(f'/project/{project_id}/data')
    project_info = data.get('project', {})
    all_tasks = data.get('tasks', [])

    if skip_tag:
        skip_tag_lower = skip_tag.lower()
        tasks = [t for t in all_tasks
                 if skip_tag_lower not in [tag.lower() for tag in t.get('tags', [])]]
        skipped_count = len(all_tasks) - len(tasks)
    else:
        tasks = all_tasks
        skipped_count = 0

    if not tasks:
        _ok({
            'batch_id': None,
            'project': project_info.get('name', project_id),
            'task_count': 0,
            'total_tasks': len(all_tasks),
            'skipped_count': skipped_count,
            'message': 'No unprocessed tasks',
        })
        return

    # Generate batch ID
    today = datetime.now().strftime('%Y-%m-%d')
    inbox_dir = Path.cwd() / 'inbox'
    inbox_dir.mkdir(parents=True, exist_ok=True)
    batch_num = 1
    while (inbox_dir / f'{today}-{batch_num:02d}.md').exists():
        batch_num += 1
    batch_id = f'{today}-{batch_num:02d}'
    date_str = datetime.now().strftime('%-m月%-d日')

    archive_rel = f'archive/{batch_id}/dida_raw.json'

    # Write inbox batch file
    lines = [
        f'# 批次: {batch_id}',
        f'# 来源: dida365',
        f'# 存档: {archive_rel}',
        '',
    ]
    for i, task in enumerate(tasks, 1):
        task_id = task.get('id', '')
        task_project_id = task.get('projectId', project_id)
        title = task.get('title', '无标题')
        content = task.get('content', '')
        priority = PRIORITY_MAP.get(task.get('priority', 0), '')
        parts = []
        if priority:
            parts.append(f'[{priority}优先]')
        parts.append(title)
        if content:
            parts.append(f'- {content}')
        line_text = ' '.join(parts)
        lines.append(f'{i}. [dida:{task_id}|{task_project_id}] {line_text}({date_str})')

    inbox_path = inbox_dir / f'{batch_id}.md'
    inbox_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')

    # Write archive
    archive_dir = Path.cwd() / 'archive' / batch_id
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_path = archive_dir / 'dida_raw.json'
    archive_data = {
        'batch_id': batch_id,
        'fetched_at': datetime.now().isoformat(),
        'source': 'dida365',
        'project': project_info,
        'tasks': tasks,
        'task_count': len(tasks),
        'skipped_count': skipped_count,
        'task_id_map': {
            str(i + 1): {
                'task_id': t.get('id', ''),
                'project_id': t.get('projectId', ''),
                'title': t.get('title', ''),
            }
            for i, t in enumerate(tasks)
        },
    }
    archive_path.write_text(
        json.dumps(archive_data, ensure_ascii=False, indent=2),
        encoding='utf-8',
    )

    _ok({
        'batch_id': batch_id,
        'project': project_info.get('name', project_id),
        'task_count': len(tasks),
        'total_tasks': len(all_tasks),
        'skipped_count': skipped_count,
        'inbox_path': str(inbox_path),
        'archive_path': str(archive_path),
    })


def cmd_append_content(args):
    """Append text to a task's content (preserves existing)."""
    task = _get(f'/project/{args.project_id}/task/{args.task_id}')
    existing_content = task.get('content', '') or ''

    marker = '📋 处理结果'
    if marker in existing_content:
        _ok({
            'status': 'skipped',
            'task_id': args.task_id,
            'reason': 'Processing summary already present in content',
        })
        return

    separator = '\n\n---\n' if existing_content.strip() else ''
    new_content = f'{existing_content}{separator}{args.text}'

    body = {
        'id': args.task_id,
        'projectId': args.project_id,
        'title': task.get('title', ''),
        'content': new_content,
        'startDate': task.get('startDate'),
        'dueDate': task.get('dueDate'),
        'isAllDay': task.get('isAllDay', True),
        'timeZone': task.get('timeZone', 'Asia/Shanghai'),
    }
    body = {k: v for k, v in body.items() if v is not None}
    _ok(_post(f'/task/{args.task_id}', body))


def _parse_attachments_from_content(content):
    if not content:
        return []
    pattern = r'!\[(image|file)\]\(([^/]+)/([^)]+)\)'
    matches = re.findall(pattern, content)
    return [{'id': m[1], 'filename': m[2], 'type': m[0]} for m in matches]


def cmd_list_attachments(args):
    task = _get(f'/project/{args.project_id}/task/{args.task_id}')
    attachments = _parse_attachments_from_content(task.get('content', ''))
    _ok({
        'task_id': args.task_id,
        'project_id': args.project_id,
        'title': task.get('title', ''),
        'attachment_count': len(attachments),
        'attachments': attachments,
    })


def cmd_download_attachment(args):
    session_token = _session_token()
    url = f'{ATTACHMENT_API_BASE}/{args.project_id}/{args.task_id}/{args.attachment_id}?action=download'
    headers = {
        'Cookie': f't={session_token}',
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36',
    }

    r = requests.get(url, headers=headers, stream=True)
    if not r.ok:
        _err(f'Download failed', r.status_code, r.text)

    content_disp = r.headers.get('Content-Disposition', '')
    filename = None
    if 'filename=' in content_disp:
        match = re.search(r'filename[*]?=["\']?([^"\';\n]+)["\']?', content_disp)
        if match:
            from urllib.parse import unquote
            filename = unquote(match.group(1))

    if not filename:
        content_type = r.headers.get('Content-Type', '')
        ext_map = {
            'image/jpeg': '.jpg', 'image/png': '.png', 'image/gif': '.gif',
            'image/webp': '.webp', 'application/pdf': '.pdf',
        }
        ext = ext_map.get(content_type.split(';')[0], '')
        filename = f'{args.attachment_id}{ext}'

    if args.output:
        output_path = Path(args.output)
        if output_path.is_dir():
            output_path = output_path / filename
    else:
        output_dir = ATTACHMENT_DOWNLOAD_DIR / args.task_id
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / filename

    with open(output_path, 'wb') as f:
        for chunk in r.iter_content(chunk_size=8192):
            f.write(chunk)

    _ok({
        'status': 'downloaded',
        'task_id': args.task_id,
        'attachment_id': args.attachment_id,
        'filename': filename,
        'path': str(output_path),
        'size_bytes': output_path.stat().st_size,
        'content_type': r.headers.get('Content-Type', 'unknown'),
    })


def cmd_download_task_attachments(args):
    task = _get(f'/project/{args.project_id}/task/{args.task_id}')
    attachments = _parse_attachments_from_content(task.get('content', ''))

    if not attachments:
        _ok({
            'task_id': args.task_id,
            'attachment_count': 0,
            'message': 'No attachments found in task',
        })
        return

    session_token = _session_token()
    output_dir = Path(args.output) if args.output else ATTACHMENT_DOWNLOAD_DIR / args.task_id
    output_dir.mkdir(parents=True, exist_ok=True)

    results = {'success': 0, 'failed': 0, 'files': [], 'errors': []}

    for att in attachments:
        att_id = att['id']
        url = f'{ATTACHMENT_API_BASE}/{args.project_id}/{args.task_id}/{att_id}?action=download'
        headers = {
            'Cookie': f't={session_token}',
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36',
        }

        try:
            r = requests.get(url, headers=headers, stream=True, timeout=30)
            if not r.ok:
                results['failed'] += 1
                results['errors'].append({'attachment_id': att_id, 'error': f'HTTP {r.status_code}'})
                continue

            filename = att['filename']
            output_path = output_dir / filename

            with open(output_path, 'wb') as f:
                for chunk in r.iter_content(chunk_size=8192):
                    f.write(chunk)

            results['success'] += 1
            results['files'].append({
                'attachment_id': att_id,
                'filename': filename,
                'path': str(output_path),
                'size_bytes': output_path.stat().st_size,
                'type': att['type'],
            })
        except Exception as e:
            results['failed'] += 1
            results['errors'].append({'attachment_id': att_id, 'error': str(e)})

    _ok({
        'task_id': args.task_id,
        'project_id': args.project_id,
        'output_dir': str(output_dir),
        'attachment_count': len(attachments),
        **results,
    })


def cmd_rollback(args):
    """Rollback tasks to pre-processing state using archive snapshot."""
    archive_path = Path.cwd() / 'archive' / args.batch_id / 'dida_raw.json'

    if not archive_path.exists():
        _err(f'Archive not found: {archive_path}')

    with open(archive_path, encoding='utf-8') as f:
        archive_data = json.load(f)

    snapshot_tasks = archive_data.get('tasks', [])
    if not snapshot_tasks:
        _err('No tasks found in archive snapshot')

    target_task_id = args.task_id
    if target_task_id:
        snapshot_tasks = [t for t in snapshot_tasks if t.get('id') == target_task_id]
        if not snapshot_tasks:
            _err(f'Task {target_task_id} not found in archive {args.batch_id}')

    processed_tags = {'已处理', '文章', '待办', '资源', '灵感', '联系人', '已跳过'}
    processed_tags_lower = {t.lower() for t in processed_tags}

    results = {'success': 0, 'failed': 0, 'errors': []}

    for snap_task in snapshot_tasks:
        tid = snap_task.get('id', '')
        pid = snap_task.get('projectId', '')
        if not tid or not pid:
            results['failed'] += 1
            results['errors'].append({'task_id': tid, 'error': 'Missing id or projectId'})
            continue

        try:
            current = _get_safe(f'/project/{pid}/task/{tid}')
            if current is None:
                results['failed'] += 1
                results['errors'].append({'task_id': tid, 'error': 'Task not found (404)'})
                continue

            current_tags = list(current.get('tags', []))
            restored_tags = [t for t in current_tags if t.lower() not in processed_tags_lower]
            original_content = snap_task.get('content', '') or ''

            body = {
                'id': tid,
                'projectId': pid,
                'title': snap_task.get('title', current.get('title', '')),
                'tags': restored_tags,
                'content': original_content,
            }
            _post_safe(f'/task/{tid}', body)
            results['success'] += 1
        except Exception as e:
            results['failed'] += 1
            results['errors'].append({'task_id': tid, 'error': str(e)})

    _ok({
        'batch_id': args.batch_id,
        'target_task_id': target_task_id,
        'total': len(snapshot_tasks),
        **results,
    })


# ── CLI ───────────────────────────────────────────────────

def main():
    p = argparse.ArgumentParser(description='Dida365 API CLI')
    sub = p.add_subparsers(dest='cmd')

    sub.add_parser('projects', help='List all projects')

    s = sub.add_parser('project', help='Get project by ID')
    s.add_argument('project_id')

    s = sub.add_parser('project-data', help='Get project with tasks')
    s.add_argument('project_id')

    s = sub.add_parser('tasks', help='List tasks in project')
    s.add_argument('project_id')

    sub.add_parser('inbox', help='List inbox tasks')

    s = sub.add_parser('task', help='Get task detail')
    s.add_argument('project_id')
    s.add_argument('task_id')

    s = sub.add_parser('create', help='Create task')
    s.add_argument('--title', required=True)
    s.add_argument('--project', dest='project_id', required=True)
    s.add_argument('--content')
    s.add_argument('--priority', type=int, choices=[0, 1, 3, 5])
    s.add_argument('--due-date')
    s.add_argument('--tags', help='Comma-separated tags')

    s = sub.add_parser('update', help='Update task')
    s.add_argument('task_id')
    s.add_argument('--project', dest='project_id', required=True)
    s.add_argument('--title')
    s.add_argument('--content')
    s.add_argument('--priority', type=int, choices=[0, 1, 3, 5])
    s.add_argument('--due-date')
    s.add_argument('--tags', help='Comma-separated tags (empty string to clear)')

    s = sub.add_parser('move', help='Move task between projects')
    s.add_argument('task_id')
    s.add_argument('--from', dest='from_project', required=True)
    s.add_argument('--to', dest='to_project', required=True)

    s = sub.add_parser('complete', help='Complete task')
    s.add_argument('project_id')
    s.add_argument('task_id')

    s = sub.add_parser('delete', help='Delete task')
    s.add_argument('project_id')
    s.add_argument('task_id')

    s = sub.add_parser('add-tag', help='Add tag to task')
    s.add_argument('task_id')
    s.add_argument('--project', dest='project_id', required=True)
    s.add_argument('--tag', required=True)

    s = sub.add_parser('remove-tag', help='Remove tag from task')
    s.add_argument('task_id')
    s.add_argument('--project', dest='project_id', required=True)
    s.add_argument('--tag', required=True)

    s = sub.add_parser('set-allday', help='Set task as all-day')
    s.add_argument('task_id')
    s.add_argument('--project', dest='project_id', required=True)

    s = sub.add_parser('create-project', help='Create project')
    s.add_argument('--name', required=True)
    s.add_argument('--color')
    s.add_argument('--view-mode', choices=['list', 'kanban', 'timeline'])
    s.add_argument('--kind', choices=['TASK', 'NOTE'])

    s = sub.add_parser('delete-project', help='Delete project')
    s.add_argument('project_id')

    s = sub.add_parser('fetch', help='Fetch tasks to inbox & archive')
    s.add_argument('project_id', nargs='?')
    s.add_argument('--skip-tag', default=None)

    s = sub.add_parser('append-content', help='Append text to task content')
    s.add_argument('task_id')
    s.add_argument('--project', dest='project_id', required=True)
    s.add_argument('--text', required=True)

    s = sub.add_parser('rollback', help='Rollback tasks to pre-processing state')
    s.add_argument('batch_id')
    s.add_argument('--task-id', dest='task_id', default=None)

    s = sub.add_parser('list-attachments', help='List attachments for a task')
    s.add_argument('task_id')
    s.add_argument('--project', dest='project_id', required=True)

    s = sub.add_parser('download-attachment', help='Download a single attachment')
    s.add_argument('task_id')
    s.add_argument('attachment_id')
    s.add_argument('--project', dest='project_id', required=True)
    s.add_argument('--output', '-o')

    s = sub.add_parser('download-task-attachments', help='Download all attachments for a task')
    s.add_argument('task_id')
    s.add_argument('--project', dest='project_id', required=True)
    s.add_argument('--output', '-o')

    args = p.parse_args()
    if not args.cmd:
        p.print_help()
        sys.exit(1)

    dispatch = {
        'projects': cmd_projects,
        'project': cmd_project,
        'project-data': cmd_project_data,
        'tasks': cmd_tasks,
        'inbox': cmd_inbox,
        'task': cmd_task,
        'create': cmd_create,
        'update': cmd_update,
        'move': cmd_move,
        'complete': cmd_complete,
        'delete': cmd_delete,
        'add-tag': cmd_add_tag,
        'remove-tag': cmd_remove_tag,
        'set-allday': cmd_set_allday,
        'create-project': cmd_create_project,
        'delete-project': cmd_delete_project,
        'fetch': cmd_fetch,
        'append-content': cmd_append_content,
        'rollback': cmd_rollback,
        'list-attachments': cmd_list_attachments,
        'download-attachment': cmd_download_attachment,
        'download-task-attachments': cmd_download_task_attachments,
    }
    dispatch[args.cmd](args)


if __name__ == '__main__':
    main()
