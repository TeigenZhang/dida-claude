# Dida365 Open API Reference

Base URL: `https://api.dida365.com/open/v1`
Auth: `Authorization: Bearer {access_token}`

## Task Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/project/{projectId}/task/{taskId}` | Get task by ID |
| POST | `/task` | Create task (body: title, projectId required) |
| POST | `/task/{taskId}` | Update task (body: id, projectId required) |
| POST | `/project/{projectId}/task/{taskId}/complete` | Complete task |
| DELETE | `/project/{projectId}/task/{taskId}` | Delete task |

## Project Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/project` | List all user projects |
| GET | `/project/{projectId}` | Get project by ID |
| GET | `/project/{projectId}/data` | Get project with undone tasks |
| POST | `/project` | Create project (body: name required) |
| POST | `/project/{projectId}` | Update project |
| DELETE | `/project/{projectId}` | Delete project |

## Task Fields

| Field | Type | Notes |
|-------|------|-------|
| id | string | Task identifier |
| projectId | string | Project ID |
| title | string | Task title |
| content | string | Task content/body |
| desc | string | Description (checklist) |
| priority | int | 0=None, 1=Low, 3=Medium, 5=High |
| status | int | 0=Normal, 2=Completed |
| kind | string | TEXT, NOTE, CHECKLIST |
| startDate | date | yyyy-MM-dd'T'HH:mm:ssZ |
| dueDate | date | yyyy-MM-dd'T'HH:mm:ssZ |
| timeZone | string | e.g. Asia/Shanghai |
| isAllDay | boolean | All day flag |
| items | array | Subtasks (ChecklistItem) |
| sortOrder | int64 | Sort order |
| repeatFlag | string | RRULE format |
| tags | string[] | Tag names (undocumented, works for read/write) |
| reminders | array | Trigger strings |

### Content Field Best Practices

The `content` field stores the task's body text. When updating tasks:

**Appending content (preserve existing)**:
1. GET the task to retrieve current `content`
2. Concatenate new text with separator (e.g., `\n\n---\n`)
3. POST update with combined content

Example:
```javascript
const task = await get(`/project/${projectId}/task/${taskId}`)
const existingContent = task.content || ''
const separator = existingContent.trim() ? '\n\n---\n' : ''
const newContent = `${existingContent}${separator}${textToAppend}`

await post(`/task/${taskId}`, {
  id: taskId,
  projectId: projectId,
  title: task.title,
  content: newContent
})
```

**Preventing duplicate appends**:
Use a marker pattern in your appended text to detect if content was already added:
```javascript
const marker = '📋 处理结果'
if (existingContent.includes(marker)) {
  // Skip: content already appended
  return
}
```

**Caveats**:
- `content` is replaced entirely on update (no partial update API)
- Empty string `""` and `null` are treated the same (both display as empty)
- Max length is undocumented but appears to be ~10,000 characters
- Markdown is supported in the Dida365 UI (lists, links, bold, etc.)

## ChecklistItem (Subtask) Fields

| Field | Type | Notes |
|-------|------|-------|
| id | string | Subtask identifier |
| title | string | Subtask title |
| status | int | 0=Normal, 1=Completed |
| sortOrder | int64 | Sort order |
| startDate | date | Start date |
| isAllDay | boolean | All day |
| timeZone | string | Timezone |
| completedTime | date | Completed time |

## Project Fields

| Field | Type | Notes |
|-------|------|-------|
| id | string | Project identifier |
| name | string | Project name |
| color | string | e.g. #F18181 |
| closed | boolean | Project closed |
| groupId | string | Group identifier |
| viewMode | string | list, kanban, timeline |
| permission | string | read, write, comment |
| kind | string | TASK, NOTE |
| sortOrder | int64 | Sort order |

## Inbox (收集箱)

The built-in inbox accepts the special project ID `inbox` in all API endpoints:

- `GET /project/inbox/data` — get inbox with all undone tasks
- `GET /project/inbox/task/{taskId}` — get inbox task
- `POST /project/inbox/task/{taskId}/complete` — complete inbox task
- `DELETE /project/inbox/task/{taskId}` — delete inbox task

Creating a task without `projectId` in the body also places it in the inbox. The actual internal projectId on inbox tasks is `inbox{userId}` (e.g. `inbox123456`), but `inbox` works as a shorthand in all endpoints.

Note: the inbox does NOT appear in the `GET /project` list.

## Moving Tasks Between Projects

No dedicated "move" endpoint. Update the task with the new projectId:

```
POST /task/{taskId}
{
  "id": "{taskId}",
  "projectId": "{newProjectId}",
  "title": "{existingTitle}"
}
```

## Tags (Undocumented)

Tags are string arrays on tasks. Not in official docs but fully functional:

- **Read**: `tags` field in task responses (e.g. `["微信采集", "周记任务"]`)
- **Set on create**: Include `"tags": ["tag1", "tag2"]` in `POST /task` body
- **Update**: Include `"tags": [...]` in `POST /task/{taskId}` body
- **Clear**: Set `"tags": []` in update body

No dedicated tag management endpoint exists. Tags are simply a field on the task object.

## ProjectData Response

`GET /project/{projectId}/data` returns:

```json
{
  "project": { ... },
  "tasks": [ ... ],
  "columns": [ ... ]
}
```

The `tasks` array contains only **undone** tasks (status=0).
