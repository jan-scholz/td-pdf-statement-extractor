# Confidential data

This repo is public. The tool processes real credit card statements, so treat
anything derived from one as confidential: names, addresses, card and account
numbers, Aeroplan numbers, statement IDs, balances, amounts, dates and merchant
names of real transactions.

- Real statements and everything derived from them (`*.pdf`, `*.csv`,
  `*.docling.md`, benchmark output) stay out of git. `.gitignore` covers these;
  never weaken those rules or force-add (`git add -f`) such files. The only
  committed PDF is the synthetic fixture `tests/doc.pdf`.
- Use only synthetic values in tests, fixtures, docs, code comments and commit
  messages. When describing results from real statements, give aggregates
  (counts, timings, "reconciles to the cent") or made-up examples, never actual
  transactions or amounts.

## Before every commit and push

1. `git status --short` — no new PDFs, CSVs or `.docling.md` files staged.
2. Read the full staged diff (`git diff --cached`) and the commit message for
   real names, numbers, amounts or merchants.
3. Before pushing, review everything not yet on the remote:
   `git log -p @{u}..HEAD`, including commit messages.
4. If anything leaked into an unpushed commit, rewrite it before pushing. If it
   was already pushed, stop and tell the user — don't force-push on your own.
