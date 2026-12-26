# Client Usage

The `Client` class is used to submit tasks to the FastWorker control plane.

For CLI submissions, `fastworker submit --task-name example --timeout 120` waits up to 120
seconds for a result after submitting the task. The default is 60 seconds, and the value
must be positive and finite. If the wait expires, use the printed task ID with
`fastworker status --task-id <uuid>` to check on the task.

## Creating a Client

```python
from fastworker import Client

client = Client()
```

### Constructor Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `discovery_address` | str | `tcp://127.0.0.1:5550` | Discovery address for finding workers |
| `serialization_format` | SerializationFormat | `JSON` | Serialization format |
| `timeout` | int | `30` | Task timeout in seconds |
| `retries` | int | `3` | Number of retries |

```python
client = Client(
    discovery_address="tcp://10.0.0.1:5550",
    timeout=60,
    retries=5
)
```

## Starting and Stopping

```python
import asyncio

async def main():
    # Starts the client on entry and stops it on exit, even on error.
    async with Client() as client:
        # Use the client...
        pass

asyncio.run(main())
```

## Submitting Tasks

### Non-Blocking (Recommended)

Returns task ID immediately:

```python
# Returns task ID immediately
task_id = await client.delay("task_name", arg1, arg2, priority="high")
print(f"Task ID: {task_id}")

# Check result later
result = await client.get_task_result(task_id)
if result:
    print(f"Result: {result.result}")
```

### Blocking

Waits for result:

```python
result = await client.submit_task(
    task_name="task_name",
    args=(arg1, arg2),
    kwargs={"keyword_arg": value},
    priority=TaskPriority.HIGH
)

if result.status == TaskStatus.SUCCESS:
    print(f"Result: {result.result}")
else:
    print(f"Error: {result.error}")
```

## Querying Results

### From Control Plane

Query results from the control plane's result cache:

```python
result = await client.get_task_result(task_id)

if result:
    print(f"Status: {result.status}")
    print(f"Result: {result.result}")
else:
    print("Result not found or expired")
```

### From Local Cache

Get result from client's local cache (only if client submitted the task):

```python
result = client.get_result(task_id)
status = client.get_status(task_id)
```

## Task Priority

```python
from fastworker.tasks.models import TaskPriority

# Using enum
task_id = await client.delay("my_task", priority=TaskPriority.CRITICAL)
task_id = await client.delay("my_task", priority=TaskPriority.HIGH)
task_id = await client.delay("my_task", priority=TaskPriority.NORMAL)
task_id = await client.delay("my_task", priority=TaskPriority.LOW)

# Using string
task_id = await client.delay("my_task", priority="high")
```

## Task Callbacks

Submit tasks with callback notifications:

```python
# Submit with callback
task_id = await client.delay_with_callback(
    "process_data",
    callback_address="tcp://127.0.0.1:6000",
    data_arg,
    callback_data={"source": "my_app", "user_id": 123}
)
```

### Callback Data Structure

When a task completes, the callback receives:

```python
{
    "task_id": "unique-task-id",
    "status": "success|failure",
    "result": "task result (if successful)",
    "error": "error message (if failed)",
    "started_at": "ISO timestamp",
    "completed_at": "ISO timestamp",
    "callback_data": {"source": "my_app", "user_id": 123}
}
```

## Error Handling

```python
try:
    task_id = await client.delay("my_task")
    result = await client.get_task_result(task_id)

    if result and result.status == TaskStatus.FAILURE:
        print(f"Task failed: {result.error}")
    elif result:
        print(f"Task succeeded: {result.result}")
    else:
        print("Task result not available")

except Exception as e:
    print(f"Client error: {e}")
```

## Result Caching

Task results are cached in the control plane:

- **Default TTL**: 1 hour
- **Default Size**: 10,000 results
- **LRU Eviction**: Least recently accessed results evicted when cache is full

## FastAPI Integration

```python
from fastapi import FastAPI
from fastworker import Client

app = FastAPI()
client = Client()

@app.on_event("startup")
async def startup_event():
    await client.start()

@app.on_event("shutdown")
async def shutdown_event():
    client.stop()

@app.post("/process/")
async def process_endpoint(data: dict):
    task_id = await client.delay("process_data", data)
    return {"task_id": task_id}

@app.get("/result/{task_id}")
async def get_result(task_id: str):
    result = await client.get_task_result(task_id)
    if result:
        return {"status": result.status.value, "result": result.result}
    return {"error": "Result not found"}
```

## Scheduled / Delayed Tasks

Submit tasks with delayed execution:

```python
# Delay by 30 seconds
task_id = await client.delay("my_task", countdown=30)

# Execute at a specific future time
from datetime import datetime, timedelta
eta = datetime.now() + timedelta(hours=2)
task_id = await client.delay("my_task", eta=eta)

# With priority
task_id = await client.delay("urgent_task", countdown=10, priority=TaskPriority.HIGH)
```

## Task Cancellation

Cancel tasks by ID:

```python
cancelled = await client.cancel_task(task_id)
if cancelled:
    print(f"Task {task_id} cancelled")
```

## Batch Submission

Submit multiple tasks in a single NNG message:

```python
tasks = [
    {"task_name": "process_user", "args": (user_id,)},
    {"task_name": "send_email", "kwargs": {"to": "user@example.com"}},
    {"task_name": "generate_report", "args": (report_id,), "countdown": 60},
]

task_ids = await client.submit_batch(tasks, default_priority=TaskPriority.NORMAL)
print(f"Submitted {len(task_ids)} tasks: {task_ids}")
```

All tasks in a batch are submitted atomically — either all are queued or none.

## Best Practices

1. **Reuse Client Instances**: Create one client instance per application
2. **Use Non-Blocking Submission**: Use `delay()` for better performance
3. **Query Results Asynchronously**: Check results when needed, not immediately
4. **Handle Errors Gracefully**: Always check task results for failures
5. **Set Appropriate Timeouts**: Adjust timeouts based on task complexity
6. **Monitor Control Plane**: Ensure control plane is running and healthy
7. **Use Batch Submission**: Group independent tasks with `submit_batch()` to reduce network overhead

## CLI Exit Codes

The `fastworker` command exits with code 0 on success and 1 on failure, so
scripts and CI jobs can tell the two apart:

- `cancel` exits 1 when the task is not found or cannot be cancelled.
- `status` exits 1 when the task is not found or has expired.
- Blocking `submit` exits 1 when the task fails, is cancelled, or times out
  waiting for its result. With `--non-blocking`, `submit` exits 0 as soon as
  the task has been submitted.
