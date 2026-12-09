# Metric catalogue on GitHub Pages

The metric catalogue is one HTML page: `docs/metric-catalogue/index.html`.
It lists every metric, the measures behind it, the constants and budgets, the
`ct_reporting` views and the ClickHouse SQL.

GitHub Pages serves that file to WCS staff who can read this repository.

## Where the page comes from

The page is built in Claude, in the Control Tower project, as the artifact
"Control Tower Metric Catalogue". The file in this repository is a copy of it.
Nothing in this repository builds the page.

## Update the page

Do this every time the catalogue changes (a metric, measure, constant, budget
or view is added or changed and the Claude artifact is updated).

1. Save the current artifact as `docs/metric-catalogue/index.html`, replacing
   the old file. Do not edit the file by hand.
2. Commit it on a branch and open a pull request.
3. Merge to `main`.
4. The workflow "Publish metric catalogue" runs and publishes the page.

To publish again without a change: run "Publish metric catalogue" from the
Actions tab.

## One-time setup

1. In the repository's Pages settings, set the source to GitHub Actions.
2. Set the site visibility to Private. If there is no visibility setting, stop:
   the site would be public. Private Pages needs GitHub Enterprise Cloud.
3. Run the workflow. It refuses to publish while the site is public.

## Who can read it

Anyone with read access to this repository, signed in to GitHub. Nobody else.
