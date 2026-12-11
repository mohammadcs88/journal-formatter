# Journal Formatter

A web app for the editorial and production team. Upload an author's manuscript as **Word (.docx)** or **LaTeX (.tex, or a .zip with figures and .bib)**, check what was extracted, and get the paper typeset in the journal's LaTeX template as:

- **PDF**: compiled in the journal layout
- **LaTeX source ZIP**: the filled `main.tex`, figures, class/style files and logos, so production can make final fixes
- **Word (.docx)**: the same content with journal styles (an approximation of the PDF layout)

Templates are added as LaTeX. Mesopotamian Academic Press journal ZIPs (the ones with `morestyles.sty` and `extrastyles.sty`) are recognised automatically. Upload the ZIP and the journal is ready, with its name, logo, URL and DOI code read from the files. **BJAI** and **BJIoT** are already installed.

## How it works

```
manuscript.docx ─┐                                   ┌─> PDF
                 ├─> read ─> paper (title, authors,   ├─> LaTeX ZIP
manuscript.zip ──┘          affiliations, abstract,   └─> Word
                            keywords, body, figures,
                            tables, equations,       ▲
                            declarations, references)│
                                 │                    │
                     editor checks & fixes ─> fill journal template (main.tex.j2) ─> latexmk
```

**Word manuscripts** are parsed with pandoc and then cleaned up for the patterns authors actually use:

- **Front matter:** the title; authors with superscript or plain-text affiliation markers (`Hassan1*`); affiliations; the corresponding author's e-mail.
- **Abstract and keywords:** `Abstract:` / `ABSTRACT` headings, and `Keywords` / `Index Terms` lines.
- **Headings:** bold or Word-styled headings with manual numbering (`1.`, `2.1`, `I.`, `A.`), which is stripped so the template numbers them.
- **Figures:** a picture with a `Figure 1.` / `Fig. 1.` caption line becomes a figure float.
- **Tables:** a `Table 1.` / `TABLE I.` caption becomes a table float.
- **Equations:** Word equations are converted, and `(1)` numbering becomes numbered equations.
- **Citations:** `[1]`, `[2, 3]`, `[4]–[6]` become `\cite{}`, linked to the reference list. Mentions like "Figure 2", "Table I" and "Eq. (3)" become cross-references.
- **Declarations:** Acknowledgments, Funding, Conflicts of Interest, Data Availability and similar sections are recognised, and each journal places them in its own order.
- **Images:** EMF/WMF/TIFF/SVG images are converted for LaTeX.

**LaTeX manuscripts** are read in all common styles (article/authblk, elsarticle, Springer Nature, IEEE, LNCS). Their figures, `.bib` files and the author's own macros come along. Author settings that would change the journal layout (`\renewcommand{\baselinestretch}`, geometry, fonts) are switched off.

Nothing is silently dropped. Anything uncertain is listed under **Please check** on the review page.

## Running it on a server (Docker, recommended)

```bash
# 1. copy this folder to the server, then:
cd journal-formatter
nano docker-compose.yml        # set the user names/passwords and SECRET_KEY
mkdir -p data && sudo chown -R 1000 data templates_store
docker compose up -d --build   # first build downloads TeX Live (~3-4 GB, 10-20 min)
```

Then open `http://SERVER:8000`. Put it behind nginx or Caddy with HTTPS (for example `formatter.mesopotamian.press`). Example Caddyfile:

```
formatter.mesopotamian.press {
    reverse_proxy localhost:8000
    request_body { max_size 150MB }
}
```

**Users.** Set `FORMATTER_USERS="harish:pw1,ritesh:pw2"` (each person gets their own login, and the papers list shows who processed what). Or set one shared `FORMATTER_PASSWORD`.

**Data.** Papers and outputs are kept in `data/jobs/` for `KEEP_JOBS_DAYS` (default 60). Templates live in `templates_store/`. Back up both folders.

## Deploying on Railway

Use the **Hobby plan or higher**. The Free/Trial plans limit images to 4 GB, and this app's image (TeX Live, pandoc, LibreOffice) is larger.

1. Put this folder in a **private GitHub repository**. In Railway: **New Project → Deploy from GitHub repo**, and pick it. Railway finds the `Dockerfile` and builds it. The first build takes about 10–20 minutes.
   (Alternative without GitHub: install the Railway CLI, then run `railway up` inside this folder.)
2. In the service, add a **Volume** with mount path **`/data`**. Papers, outputs and templates are kept there, so they survive redeploys. The templates that ship with the app (bjai, bjiot) are copied onto the volume on first start.
3. Under **Variables**, add:
   - `RAILWAY_RUN_UID` = `0` (Railway volumes are owned by root)
   - `FORMATTER_USERS` = `harish:password1,ritesh:password2,editor:password3`
   - `SECRET_KEY` = any long random text (optional: otherwise one is generated and kept on the volume)
4. **Settings → Networking → Custom Domain:** enter `formatter.mesopotamian.press`. Railway shows a **CNAME** value. Add that CNAME record in your domain's DNS (hPanel → Domains → DNS / Nameservers). HTTPS is set up automatically.

To update the app later, push to GitHub and Railway rebuilds. Templates and papers on the volume are kept.

## Running it without Docker (one PC or a VM)

Needs Python 3.10+, TeX Live (full, or latex-extra + fonts-extra + publishers + science + plain-generic + xetex), `latexmk` and **pandoc 3.x**. LibreOffice and poppler-utils are optional (EMF/WMF figures and PDF figures in Word output).

```bash
pip install -r requirements.txt
FORMATTER_PASSWORD=choose-one python app.py      # http://127.0.0.1:8000
```

## Daily use

1. **Papers → Format a paper.** Choose the journal, upload the `.docx` / `.tex` / `.zip`.
2. **Check** the title, authors (affiliation numbers, e-mail, ORCID, corresponding), affiliations, abstract, keywords, declarations and references. Fill the production fields: DOI, first page, received/accepted/published dates. The body text is under *Advanced* if something needs fixing.
3. **Save and build.** Preview the PDF in the page, then download the PDF, LaTeX ZIP or Word file. Any LaTeX problems are listed with the exact line.
4. Need a change? **Edit and rebuild.** Every paper keeps its own history in the list.

## Adding the other journals

**Journal templates → Add a template.** Upload the journal's LaTeX ZIP.

- **MAP journals** are detected automatically, and the template id comes from the DOI code (for example `mjcs`). If a journal's style files differ from the standard MAP layout, you'll get a note.
- **Then open the template:** fill in the **ISSN** (the MAP ZIPs show `xxxx-xxxx`) and press **Test with sample Word paper**.
- **Other publishers' templates:** a starter is generated from their `.tex`. See [docs/ADDING_A_TEMPLATE.md](docs/ADDING_A_TEMPLATE.md).

## Command line (batch jobs)

```bash
python -m formatter build paper.docx -t bjai -o out/ --set doi=10.58496/BJAI/2026/001 --set first_page=45
python -m formatter read paper.docx           # show what was extracted
python -m formatter templates                 # list templates
python -m formatter add-template MJCS_latex.zip
```

## Project layout

```
app.py                     web app (Flask)
formatter/
  docx_reader.py           Word -> paper
  latex_reader.py          LaTeX -> paper
  latex_post.py            figures, tables, citations, cross-references
  render.py                fill main.tex.j2 (Jinja2 with LaTeX-safe delimiters)
  compiler.py              latexmk + log summary
  docx_writer.py           Word output
  templates.py, families.py, starter.py   template install / MAP auto-setup / starter generator
templates_store/           installed journal templates (bjai, bjiot, ...)
template_families/map/     shared MAP layout (parameterised morestyles.sty / extrastyles.sty)
examples/templates/        two demo templates for reference
samples/                   test manuscripts used by "Test with sample paper"
```

## Limits worth knowing

- The Word output follows the content and numbering of the PDF, but not its exact page layout.
- Word references are kept as the author typed them (style is not re-formatted). LaTeX papers with a `.bib` file are re-formatted in the journal's BibTeX style (IEEEtran for MAP).
- Arabic or other non-Latin scripts need `engine: xelatex` and a template with Arabic fonts (for example for a history and Islamic studies journal).
- Very unusual manuscript layouts (author details in tables, text boxes) may need fixing on the review page.
