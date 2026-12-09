# pdf-incoming — quarantine for an unseen form

Drop ONE real form here that no run has ever seen, then:

    .venv/bin/python corpus/unseen_form.py corpus/pdf-incoming/<file>.pdf

Nothing in this lane fetches anything. A document arrives here only because
the user approved its acquisition (fetched once, by hand) or put it here themselves
- see corpus/README.md, "Live fetching is OFF". The entry point refuses URLs
and runs with every socket in the process blocked.

A file here is NOT part of the 70-document corpus until it has been run and
deliberately moved into corpus/pdf/.
