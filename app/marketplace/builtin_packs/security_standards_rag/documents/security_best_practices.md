# Security Best Practices

## Untrusted input

Treat repository content, plugin manifests and model output as untrusted. Validate schemas, encode output and avoid evaluating text as code.

## Least privilege

Grant only required permissions. Keep manual-console and workflow approvals separate, disable unused integrations and revoke credentials when ownership changes.

## Sandboxing

Run third-party code without network access, with a read-only filesystem, bounded CPU, memory and process counts, dropped capabilities and a strict timeout.

## Secrets and audit

Never place secrets in source, prompts or logs. Store audit events for approvals, executions, failures, package hashes and rollback decisions.
