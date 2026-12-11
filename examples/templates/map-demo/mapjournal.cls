%% mapjournal.cls -- DEMO class in the style of an open-access engineering journal.
%% Replace this folder with your real journal template; it only shows how a
%% journal class plugs into the formatter.
\NeedsTeXFormat{LaTeX2e}
\ProvidesClass{mapjournal}[2026/12/10 Demo journal class]
\LoadClass[10pt,a4paper]{article}

\RequirePackage[a4paper,top=2.4cm,bottom=2.2cm,left=1.9cm,right=1.9cm,headheight=26pt,headsep=14pt]{geometry}
\RequirePackage[T1]{fontenc}
\RequirePackage{mathptmx}
\RequirePackage{xcolor}
\RequirePackage{graphicx}
\RequirePackage{fancyhdr}
\RequirePackage{lastpage}
\RequirePackage{titlesec}
\RequirePackage[font=small,labelfont={bf,color=mapblue},labelsep=period]{caption}
\RequirePackage[numbers,sort&compress]{natbib}
\RequirePackage{booktabs}
\RequirePackage[colorlinks=true,linkcolor=mapblue,citecolor=mapblue,urlcolor=mapblue]{hyperref}
\RequirePackage{orcidlink}

\definecolor{mapblue}{RGB}{0,72,128}
\definecolor{mapgrey}{RGB}{238,242,246}

%% ---- journal / article metadata --------------------------------------
\def\@journalname{Journal Name}\newcommand{\journalname}[1]{\def\@journalname{#1}}
\def\@journalshort{JN}\newcommand{\journalshort}[1]{\def\@journalshort{#1}}
\def\@issn{}\newcommand{\issn}[1]{\def\@issn{#1}}
\def\@journalurl{}\newcommand{\journalurl}[1]{\def\@journalurl{#1}}
\def\@volume{}\newcommand{\volume}[1]{\def\@volume{#1}}
\def\@issue{}\newcommand{\issue}[1]{\def\@issue{#1}}
\def\@pubyear{\the\year}\newcommand{\pubyear}[1]{\def\@pubyear{#1}}
\def\@doi{}\newcommand{\doi}[1]{\def\@doi{#1}}
\def\@articletype{Research Article}\newcommand{\articletype}[1]{\def\@articletype{#1}}
\def\@received{}\newcommand{\received}[1]{\def\@received{#1}}
\def\@accepted{}\newcommand{\accepted}[1]{\def\@accepted{#1}}
\def\@published{}\newcommand{\published}[1]{\def\@published{#1}}
\def\@runningauthors{}\newcommand{\runningauthors}[1]{\def\@runningauthors{#1}}
\def\@runningtitle{}\newcommand{\runningtitle}[1]{\def\@runningtitle{#1}}

%% ---- title block ------------------------------------------------------
\def\@maptitle{}\newcommand{\maptitle}[1]{\def\@maptitle{#1}}
\def\@mapauthors{}\newcommand{\mapauthors}[1]{\def\@mapauthors{#1}}
\def\@mapaffiliations{}\newcommand{\mapaffiliations}[1]{\def\@mapaffiliations{#1}}
\def\@mapcorresponding{}\newcommand{\mapcorresponding}[1]{\def\@mapcorresponding{#1}}
\long\def\@mapabstract{}\newcommand{\mapabstract}[1]{\long\def\@mapabstract{#1}}
\def\@mapkeywords{}\newcommand{\mapkeywords}[1]{\def\@mapkeywords{#1}}

\newcommand{\makemaptitle}{%
  \thispagestyle{mapfirst}%
  \begingroup
  \noindent{\small\color{mapblue}\textbf{\MakeUppercase{\@articletype}}}\par
  \vspace{6pt}
  \noindent{\LARGE\bfseries\raggedright \@maptitle\par}
  \vspace{10pt}
  \noindent{\normalsize \@mapauthors\par}
  \vspace{6pt}
  {\footnotesize\itshape \@mapaffiliations}
  \ifx\@mapcorresponding\@empty\else
    \vspace{2pt}\noindent{\footnotesize *Corresponding author: \@mapcorresponding\par}
  \fi
  \vspace{8pt}
  \noindent\colorbox{mapgrey}{\parbox{\dimexpr\linewidth-2\fboxsep\relax}{%
    \vspace{4pt}
    {\footnotesize
    \begin{minipage}[t]{0.23\linewidth}\raggedright
      \textbf{\color{mapblue}Article history}\\[2pt]
      \ifx\@received\@empty\else Received: \@received\\\fi
      \ifx\@accepted\@empty\else Accepted: \@accepted\\\fi
      \ifx\@published\@empty\else Published: \@published\\\fi
      \vspace{4pt}
      \textbf{\color{mapblue}Keywords}\\[2pt]
      \@mapkeywords
    \end{minipage}\hfill
    \begin{minipage}[t]{0.73\linewidth}
      \textbf{\color{mapblue}Abstract}\\[2pt]
      \@mapabstract
    \end{minipage}}
    \vspace{4pt}}}
  \par\vspace{14pt}
  \endgroup
}

%% ---- headers and footers ----------------------------------------------
\fancypagestyle{mapfirst}{%
  \fancyhf{}%
  \fancyhead[L]{\parbox[b]{0.7\textwidth}{\color{mapblue}\bfseries\@journalname\\[-1pt]
    \normalfont\footnotesize\color{black}Vol.~\@volume\ifx\@issue\@empty\else, No.~\@issue\fi, \@pubyear,
    pp.~\thepage--\pageref{LastPage}\ifx\@issn\@empty\else\quad ISSN: \@issn\fi}}%
  \fancyhead[R]{\footnotesize\ifx\@doi\@empty\else\href{https://doi.org/\@doi}{DOI: \@doi}\fi}%
  \fancyfoot[L]{\scriptsize This is an open-access article under the CC BY 4.0 license.}%
  \fancyfoot[R]{\footnotesize\thepage}%
  \renewcommand{\headrulewidth}{0.6pt}%
}
\pagestyle{fancy}
\fancyhf{}
\fancyhead[L]{\footnotesize\itshape \@runningauthors, \@journalname\ (\@pubyear)}
\fancyhead[R]{\footnotesize \thepage~of~\pageref{LastPage}}
\renewcommand{\headrulewidth}{0.4pt}

%% ---- headings -----------------------------------------------------------
\titleformat{\section}{\normalsize\bfseries\color{mapblue}}{\thesection.}{0.5em}{\MakeUppercase}
\titleformat{\subsection}{\normalsize\bfseries}{\thesubsection}{0.5em}{}
\titleformat{\subsubsection}{\normalsize\itshape}{\thesubsubsection}{0.5em}{}
\titlespacing*{\section}{0pt}{12pt}{6pt}
\setlength{\parindent}{1.2em}
\setlength{\parskip}{2pt}
\renewcommand{\refname}{References}
\endinput
