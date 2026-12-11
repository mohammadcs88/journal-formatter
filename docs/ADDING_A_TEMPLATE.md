# Adding a journal template

A template is a folder in `templates_store/<id>/`:

| File | What it is |
|---|---|
| `template.yaml` | settings: journal name, ISSN, website, LaTeX engine, BibTeX style, production fields |
| `main.tex.j2` | the journal's main `.tex`, with placeholders where the paper goes |
| `*.cls *.sty *.bst *.png …` | everything the journal's LaTeX needs (class, styles, logos) |
| `reference.docx` (optional) | Word styles for the `.docx` output |
| `preview.pdf` (optional) | the journal's own sample PDF, for comparison |

## The easy cases

- **Mesopotamian Academic Press journal:** upload the ZIP on **Journal templates**. Done. Then fill the ISSN in the settings and run a test.
- **Another publisher's template:** upload its ZIP with a template id. The app generates `main.tex.j2` from the sample `.tex` (title, authors, abstract, keywords, body and references replaced by placeholders), marking the author block with `%% CHECK`. Open the template, compare it with the journal's sample, adjust, and **Test with sample Word paper**.

## Placeholder syntax

Templates use Jinja2 with delimiters that do not clash with LaTeX braces:

| | |
|---|---|
| `((( title )))` | insert a value |
| `((* if production.doi *)) … ((* endif *))` | condition |
| `((* for a in authors *)) … ((* endfor *))` | loop |
| `((= note =))` | comment (do not put `=))` inside a comment) |
| `((( keywords|join('; ') )))` | filter |

Filters: `e` (escape plain text for LaTeX), `urlsafe` (for `\href` targets), `join_and` (`A, B and C`), `surname`.

## Values available in main.tex.j2

| Value | Contents |
|---|---|
| `title`, `short_title`, `running_title` | title (LaTeX) |
| `authors` | list; each has `name`, `surname`, `affiliations` (list of numbers), `aff_labels` (`"1,2"`), `markers` (`"1,2,*"`), `email`, `email_raw`, `orcid`, `corresponding`, `index`, `is_first`, `is_last` |
| `affiliations` | list; each has `index`, `text` |
| `corresponding_authors`, `corresponding` | the corresponding author(s) |
| `running_authors` | "Hassan", "Hassan and Ali" or "Hassan et al." |
| `abstract` | LaTeX |
| `keywords` | list (escaped) |
| `body` | the main text (sections, figures, tables, equations) |
| `back_matter` | list of declarations; each has `key`, `title`, `content` |
| `back` | same by key: `back.acknowledgments`, `back.funding`, `back.conflicts`, `back.data_availability`, `back.author_contributions`, `back.ethics` |
| `back_matter_latex` | all declarations as `\section*{}` blocks |
| `bibliography` | ready-to-use references (`thebibliography`, or `\bibliographystyle{}` + `\bibliography{}` for .bib papers) |
| `journal.*` | everything under `journal:` in template.yaml |
| `production.*` | the production fields (escaped); `production_raw.*` unescaped (for URLs) |
| `preamble_extras` | compatibility code + the author's macros: put it just before `\begin{document}` (added automatically if missing) |

If a template has no place for the declarations or the bibliography, they are added after the body so nothing is lost.

## template.yaml

```yaml
name: "MJCS - Mesopotamian Journal of Computer Science"
engine: pdflatex            # xelatex for Arabic / other scripts
bibliography_style: IEEEtran
citations: numeric          # numeric | author-year (affects the Word output)
expected_back_matter: [conflicts, funding, acknowledgments]   # flagged if missing
journal:
  name: "Mesopotamian Journal of Computer Science"
  short_name: "MJCS"
  issn: "2958-6631"
  website: "https://mesopotamian.press/journals/index.php/CS/index"
fields:                     # production fields on the review page, with defaults
  article_type: "Research Article"
  volume: "2026"
  first_page: "1"
  doi: ""
  received: ""
  accepted: ""
  published: ""
field_hints:
  doi: "10.58496/MJCS/2026/001"
```

## The MAP family

`template_families/map/` holds the shared MAP layout. `morestyles.sty` and `extrastyles.sty` are the journals' own files, with the hard-coded values (`Vol.2023, 560-571`, the DOI, `xxxx-xxxx`, `XXXX@XXXX.com`, the journal URL) replaced by macros that `main.tex.j2` fills. A change to the MAP design made there applies to journals installed afterwards. To update the journals already installed, copy the changed files into each `templates_store/<id>/` folder (or re-upload their ZIPs with *Replace*).
