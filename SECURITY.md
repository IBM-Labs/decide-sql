# Security Policy

## Supported Versions

DecideSQL is provided without an obligation to provide updates or support (see the
[IBM Public Repository Disclosure](README.md#ibm-public-repository-disclosure)). Fixes, if any, are made to the latest
release only.

| Version | Supported          |
| ------- | ------------------ |
| 0.1.x   | :white_check_mark: |

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub issues.**

Report a vulnerability privately through GitHub: on the repository's **Security** tab, choose
**Report a vulnerability** (see
[Privately reporting a security vulnerability](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately)).
Alternatively, report it to the IBM Product Security Incident Response Team (PSIRT) following the
[IBM Security Vulnerability Management](https://www.ibm.com/trust/security-vulnerability-management) pages.

Please include a description of the issue, the steps to reproduce it, the affected versions and, if known,
mitigations.

Keep in mind that the web interface runs any SQL its users send; serve it on a loopback address, or behind your own
access control, as [docs/web-interface.md](docs/web-interface.md) describes.
