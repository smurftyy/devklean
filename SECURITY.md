# Security Policy

devklean removes files on behalf of its users, so defects that could cause unintended data loss are treated as security issues.

## Supported versions

Only the latest release published on [PyPI](https://pypi.org/project/devklean/) receives fixes. Please upgrade before reporting:

```bash
pipx upgrade devklean
```

## What counts as a security issue

- Any path by which devklean could move to the trash, or permanently remove, a file or directory **outside the root that was scanned**.
- Bypasses of the protected-path checks (`SafetyValidator`: filesystem root, system directories, the home directory itself, mount points).
- Symlink or junction handling that causes a target outside the scanned root to be affected.
- Ordering defects in which an original is removed before its replacement (for example, a compressed archive) is safely in the trash.
- Metadata or history handling that could cause `restore` to overwrite existing data.

General bugs that do not risk data loss should be reported as regular [issues](https://github.com/smurftyy/devklean/issues).

## Reporting a vulnerability

Please **do not open a public issue**. Report privately through GitHub's [private vulnerability reporting](https://github.com/smurftyy/devklean/security/advisories/new), or by email to **xanesfkasmurftyy@gmail.com**.

Include:

- devklean version, operating system and Python version
- the command run and a minimal directory layout that reproduces the problem
- what was affected and what you expected

You can expect an acknowledgement within 7 days. Once a fix is released, the advisory will be published and reporters credited unless they prefer otherwise.
