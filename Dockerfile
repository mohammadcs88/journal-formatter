# Journal Formatter - web app with TeX Live, pandoc and LibreOffice.
# Works on any Docker host and on Railway (see README: "Deploying on Railway").
#   docker build -t journal-formatter .
#   docker run -d -p 8000:8000 -v jf-data:/app/data -v jf-templates:/app/templates_store \
#       -e FORMATTER_USERS="harish:CHANGE_ME,ritesh:CHANGE_ME" -e SECRET_KEY="long-random-string" journal-formatter
FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1
ARG PANDOC_VERSION=3.1.13

# TeX Live: latex-extra (journal packages), fonts-extra (dutchcal, tfrupee), publishers (IEEEtran),
# science, plain-generic (soul), xetex (for Arabic / other scripts), font-utils (epstopdf)
RUN apt-get update && apt-get install -y --no-install-recommends \
        texlive-latex-base texlive-latex-recommended texlive-latex-extra \
        texlive-fonts-recommended texlive-fonts-extra texlive-publishers texlive-science \
        texlive-plain-generic texlive-xetex texlive-font-utils texlive-bibtex-extra texlive-lang-arabic \
        latexmk poppler-utils librsvg2-bin libreoffice-draw libreoffice-writer ghostscript \
        fonts-dejavu fonts-liberation curl ca-certificates \
    && curl -fsSL -o /tmp/pandoc.deb \
        "https://github.com/jgm/pandoc/releases/download/${PANDOC_VERSION}/pandoc-${PANDOC_VERSION}-1-$(dpkg --print-architecture).deb" \
    && dpkg -i /tmp/pandoc.deb && rm /tmp/pandoc.deb \
    && apt-get purge -y curl && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN chmod +x /app/docker-entrypoint.sh \
    && useradd -m -u 1000 formatter && mkdir -p /app/data && chown -R formatter /app/data /app/templates_store
# On Railway set RAILWAY_RUN_UID=0 (its volumes are owned by root)
USER formatter

ENV PORT=8000
EXPOSE 8000
CMD ["/app/docker-entrypoint.sh"]
