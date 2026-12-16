# Metadata cleanup

The previous generic metadata directory in S3, `documents/knowledge/metadata/`, is currently being indexed as content. Before the next ingestion, remove that indexed content and use one metadata sidecar beside each Markdown document instead.

Desired layout:

```text
documents/knowledge/01-about-pmml/about-pmml.md
documents/knowledge/01-about-pmml/about-pmml.md.metadata.json
```

This repository does not execute S3 removal, upload, or ingestion commands. Review the generated manifest and perform those operations manually with the approved deployment process.