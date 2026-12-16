# Streaming operations

The streaming route is `POST /api/v1/chat/stream` and returns `text/event-stream`.

Live Bedrock streaming requires the runtime identity to have:

```text
bedrock:InvokeModelWithResponseStream
```

The repository tests do not make AWS calls. Do not remove, upload, or ingest S3 content automatically; review the generated PMML knowledge manifest and perform those operations manually through the approved deployment process.