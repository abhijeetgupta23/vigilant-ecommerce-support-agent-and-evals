# Holdout checks

`tests.tar.gz.enc` holds tests the builder never sees. They are written from each issue's acceptance
scenarios by a separate session after AG marks the issue `ready`, then sealed with `scripts/holdout.sh seal`.

CI opens them with the `HOLDOUT_KEY` secret, runs them, and prints only the pass/fail count.
