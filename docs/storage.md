# Local runtime storage

To redirect SDK journals and Explorer data, create ~/.config/researcher/storage.json
in the account running both processes. Use absolute directory paths, for example

    {"/work/framework/dev": "/private/project/runs"}

The first matching directory wins. Relative inputs resolve from the working
directory. Explicit paths outside the configured tree and shell redirects
are unaffected. Stop writers and move existing data before switching.
Restart services after configuration changes.

## Repository checks

CI scans the Git index. Set the GitHub Actions repository variable
PRIVATE_IDENTIFIER_HASHES to space-separated length:digest entries.
For each restricted term, lowercase ASCII, remove everything except a-z and
0-9, then use the normalized byte length and SHA-256 hex digest. Keep the
original terms outside the repository. Hashes can be guessed for short terms.

For a local check, export the same variable and run
`python -I -S tools/check_boundary.py`. Rejected entry numbers correspond to
`git ls-files` starting at 1. Runtime files are blocked. Review any necessary
binary assets before adding their exact SHA-256 hex digests to the optional
APPROVED_BINARY_HASHES variable, separated by spaces. This check covers the
current snapshot only and cannot identify all proprietary logic.
