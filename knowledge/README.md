# PMML Knowledge Base — Content Guide

## Purpose

This directory contains the approved knowledge content used by the PMML AI Chatbot.

In **mock/development mode**, the chatbot reads Markdown files from `knowledge/sample/` to answer visitor questions.

In **production mode** (AWS Bedrock), these documents should be ingested into an Amazon Bedrock Knowledge Base backed by Amazon S3 and a vector store.

---

## Directory Structure

```text
knowledge/
├── README.md                   ← This file
├── manifest.example.json       ← Example document manifest
└── sample/                     ← Sample/placeholder content for development
    ├── about_pmml.md
    ├── visitor_information.md
    ├── library_and_archives.md
    ├── contact_information.md
    └── planetarium.md
```

---

## Content Rules

All documents in this knowledge base must follow these rules:

1. **Approved content only** — Every document must be reviewed and approved by the PMML Content Team before ingestion.
2. **No stale information** — Remove or update content that is outdated (old ticket prices, changed timings, past events).
3. **Atomic documents** — Prefer one document per topic area rather than large multi-topic documents.
4. **Source attribution** — Each document should include its source URL and last-reviewed date.
5. **Clean text** — Remove navigation menus, cookie banners, footers, and duplicate headers from scraped content.
6. **No fabricated facts** — Do not include speculative or invented information.
7. **Mark placeholders clearly** — Sample/placeholder documents must be clearly labelled.

---

## Document Metadata Header Format

Include a standard header comment at the top of each Markdown document:

```markdown
<!-- Source: https://pmml.gov.in/page | Last Reviewed: YYYY-MM-DD | Approved: true | Owner: PMML Content Team -->
```

---

## Approved Content Categories

The following categories of content are suitable for inclusion:

| Category | Description | Priority |
|---|---|---|
| About PMML | Institution overview, history, mission | High |
| Visitor Information | Timings, tickets, directions, accessibility | High |
| Museum (Sangrahalaya) | Galleries, exhibits, Anubhuti Zone | High |
| Planetarium | Shows, timings, school visits | High |
| Library | Services, catalogue access, hours | Medium |
| Archives | Holdings, access procedures, digital archives | Medium |
| Events | Current and upcoming events (refresh frequently) | Medium |
| Contact | Official contact details, departments | High |
| Policies | Privacy, RTI, accessibility policies | Low |
| CCS | Fellowship, seminars, publications | Low |
| FAQs | Official PMML FAQ content | High |

---

## Replacing Sample Content

Before production:

1. Obtain written approval from the PMML Content Team for each document.
2. Update the metadata header to `Approved: true`.
3. Update `manifest.example.json` (or your production manifest) with accurate metadata.
4. Ingest approved documents into the Bedrock Knowledge Base via S3 + ingestion job.
5. Run test queries against the production Knowledge Base to verify retrieval quality.
6. Obtain sign-off from the PMML Content Owner before enabling `AI_PROVIDER=bedrock`.

---

## Bedrock Ingestion Workflow

```text
1. Prepare documents in Markdown or PDF format
2. Upload to the approved S3 bucket
3. Trigger a Bedrock Knowledge Base ingestion job
4. Verify ingestion status and chunk counts
5. Run test queries via /ready endpoint and Bedrock console
6. Enable in production by setting AI_PROVIDER=bedrock and BEDROCK_KNOWLEDGE_BASE_ID
```

Refer to `docs/aws-bedrock-setup.md` for detailed Bedrock configuration instructions.

---

## Content Refresh Policy

- **Static content** (about, contact, policies): Review quarterly or on any update to the PMML website.
- **Operational content** (timings, tickets, events): Review monthly or on any change.
- **Events content**: Refresh before each event season; remove stale event entries.

---

*This knowledge base is maintained by the PMML Content Team. Questions? Contact the PMML digital team.*
