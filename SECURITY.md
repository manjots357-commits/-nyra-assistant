# Security Policy

## Supported Versions

Security updates and patches are provided for the following versions:

| Version | Supported          |
| ------- | ------------------ |
| 26.x.x  | :white_check_mark: |
| < 26.0  | :x:                |

## Reporting a Vulnerability

We take the security and privacy of Cyber ASSISTANT users very seriously. If you discover a security vulnerability or potential privacy leak, please follow these guidelines:

1. **Do not create a public GitHub issue** for undisclosed security vulnerabilities.
2. Report the vulnerability privately by emailing the maintainer directly at:
   - **Email**: `manjots357@gmail.com`
   - Include `[SECURITY] Cyber Vulnerability Report` in the subject line.
3. Provide detailed steps to reproduce the vulnerability, including:
   - Attack scenario or reproduction script.
   - Affected components, functions, or API endpoints.
   - Any proof-of-concept material or logs (with personal data redacted).
4. You will receive an initial response acknowledging your report within 48 hours.
5. We will coordinate a remediation timeline and publish an advisory once the fix is verified and deployed.

## Security Architecture & Best Practices

- **Zero-Shell Invariant**: Cyber is architected with strict command allowlists; voice inputs are never passed to PowerShell, cmd.exe, or raw bash subprocesses.
- **Local-First Boundary**: The web dashboard binds to `127.0.0.1` by default and enforces token-based authentication.
- **Credential Sanitization**: The logging system automatically redacts API keys, tokens, and passwords across all runtime logs.
