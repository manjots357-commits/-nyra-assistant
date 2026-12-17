# Contributing to Cyber ASSISTANT

Thank you for your interest in contributing to **Cyber ASSISTANT**! We welcome community contributions to help improve our voice-driven, modular AI operating companion for Windows.

## Code of Conduct

This project adheres to the [Contributor Covenant Code of Conduct](CODE_OF_CONDUCT.md). By participating, you are expected to uphold this code.

## How to Contribute

### 1. Reporting Bugs
- Search existing issues to ensure the bug hasn't already been reported.
- If not reported, open a new issue using our [Bug Report Template](.github/ISSUE_TEMPLATE/bug_report.md).
- Include clear steps to reproduce, expected vs. actual behavior, Windows version, and sanitized logs.
- **Never include secrets, API keys, or personal tokens in bug reports or stack traces.**

### 2. Suggesting Enhancements
- Check our existing issues and discussion threads.
- Submit a detailed feature request with use cases, rationale, and potential implementation approaches.

### 3. Pull Requests
- Fork the repository and create a branch from `main`:
  ```powershell
  git checkout -b feature/your-feature-name
  ```
- Keep changes scoped, minimal, and focused on one issue or feature at a time.
- Write or update tests in `tests/` covering your changes.
- Ensure all existing and new tests pass locally before submitting:
  ```powershell
  .\.venv\Scripts\Activate.ps1
  python -m pytest -q
  ```
- Submit your pull request with a descriptive title and fill out the [Pull Request Template](.github/PULL_REQUEST_TEMPLATE.md).

## Development Setup

1. **Prerequisites**:
   - Windows 10/11
   - Python 3.10+ (Python 3.12 recommended)
   - PowerShell 5.1+ or Windows Terminal

2. **Setup Environment**:
   ```powershell
   git clone https://github.com/manjots357-commits/-nyra-assistant.git
   cd -cyber-assistant
   .\scripts\setup.ps1
   ```

3. **Running Preflight Diagnostics**:
   ```powershell
   .\.venv\Scripts\python.exe main.py --check
   ```

## Architectural Guidelines

- **Zero-Shell Execution from Spoken Voice**:
  Voice and external inputs must strictly route through explicit allowlists and structured command registries. Arbitrary command line or shell execution from raw input is strictly prohibited.
- **Modular Boundaries**:
  New integrations belong in dedicated submodules under `app/` and expose explicit handlers rather than modifying core routing logic directly.
- **Privacy & Safety First**:
  Secrets must always stay in `.env` and never be committed to git or printed in logs. Log lines must pass through `RedactingFilter`.

## License

By contributing to Cyber ASSISTANT, you agree that your contributions will be licensed under the project's [MIT License](LICENSE).
