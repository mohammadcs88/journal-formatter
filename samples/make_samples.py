"""Build the sample manuscripts used to test the formatter.

    python samples/make_samples.py

Creates:
  samples/sample_paper.docx  - a Word manuscript written the way authors usually
                               write them (bold numbered headings, superscript
                               affiliations, [n] citations, captions as text)
  samples/sample_latex.zip   - a LaTeX manuscript (authblk + .bib + figure)
"""
import io
import os
import subprocess
import tempfile
import zipfile

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from docx import Document  # noqa: E402
from docx.enum.text import WD_ALIGN_PARAGRAPH  # noqa: E402
from docx.shared import Pt  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def make_figure(path):
    fig, ax = plt.subplots(figsize=(6, 3.2), dpi=150)
    epochs = list(range(1, 21))
    ax.plot(epochs, [0.70 + 0.012 * e - 0.0002 * e * e for e in epochs], label="Training")
    ax.plot(epochs, [0.68 + 0.011 * e - 0.0002 * e * e for e in epochs], label="Validation")
    ax.set_xlabel("Epoch")
    ax.set_ylabel("Accuracy")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


MARKDOWN = r"""
**A Lightweight Deep Learning Model for Intrusion Detection in IoT Networks**

Ahmed K. Hassan^1^, Sara M. Ali^2,\*^, John Smith^1^

^1^ Department of Computer Science, Aliraqia University, Baghdad, Iraq

^2^ College of Engineering, University of Baghdad, Baghdad, Iraq

\*Corresponding author: sara.ali@uobaghdad.edu.iq

**Abstract:** The rapid growth of Internet of Things (IoT) devices has widened the attack surface of modern networks. This paper proposes a lightweight convolutional model for intrusion detection that runs on constrained edge devices. Evaluated on two public datasets, the model reaches 98.7% accuracy while using 60% fewer parameters than comparable models.

**Keywords:** intrusion detection; Internet of Things; deep learning; edge computing

**1. Introduction**

IoT networks connect billions of devices with limited computing power [1]. Classical signature-based intrusion detection systems struggle with unseen attacks [2, 3], and recent work has turned to machine learning [4]–[6]. However, most deep models are too heavy for edge hardware.

The contributions of this paper are:

- a compact convolutional architecture for traffic classification;
- an evaluation on two public IoT datasets;
- a comparison with five state-of-the-art baselines.

# 2. Related Work

## 2.1 Deep Learning Approaches

Deep neural networks have been applied to intrusion detection with strong results [7]. The model in [8] uses recurrent layers, while [9] relies on autoencoders.

**3. Proposed Method**

Each traffic window $x \in \mathbb{R}^{n}$ is mapped to a class probability by

$$ \hat{y} = \operatorname{softmax}\left( W_2 \, \sigma(W_1 x + b_1) + b_2 \right) $$ (1)

where $\sigma$ is the ReLU activation. The loss is the cross-entropy

$$ \mathcal{L} = -\sum_{c=1}^{C} y_c \log \hat{y}_c $$ (2)

![](fig_accuracy.png)

Figure 1. Training and validation accuracy of the proposed model.

Table 1 compares the proposed model with the baselines.

Table 1. Accuracy and model size of the compared methods.

| Method | Accuracy (%) | Parameters (M) |
|:-------|-------------:|---------------:|
| CNN-LSTM [7] | 97.9 | 4.1 |
| Autoencoder [9] | 96.5 | 2.7 |
| Proposed | 98.7 | 1.6 |

**4. Conclusion**

A lightweight intrusion detection model for IoT networks was presented. Future work will study federated training [10].

**Acknowledgments**

The authors thank the IoT Security Lab at Aliraqia University for providing computing resources.

**Conflicts of Interest**

The authors declare no conflict of interest.

**References**

\[1\] A. Al-Fuqaha, M. Guizani, M. Mohammadi, M. Aledhari, and M. Ayyash, "Internet of Things: A survey on enabling technologies, protocols, and applications," *IEEE Communications Surveys & Tutorials*, vol. 17, no. 4, pp. 2347–2376, 2015.

\[2\] H.-J. Liao, C.-H. R. Lin, Y.-C. Lin, and K.-Y. Tung, "Intrusion detection system: A comprehensive review," *Journal of Network and Computer Applications*, vol. 36, no. 1, pp. 16–24, 2013.

\[3\] R. Sommer and V. Paxson, "Outside the closed world: On using machine learning for network intrusion detection," in *Proc. IEEE Symposium on Security and Privacy*, 2010, pp. 305–316.

\[4\] N. Shone, T. N. Ngoc, V. D. Phai, and Q. Shi, "A deep learning approach to network intrusion detection," *IEEE Transactions on Emerging Topics in Computational Intelligence*, vol. 2, no. 1, pp. 41–50, 2018.

\[5\] Y. Mirsky, T. Doitshman, Y. Elovici, and A. Shabtai, "Kitsune: An ensemble of autoencoders for online network intrusion detection," in *Proc. NDSS*, 2018.

\[6\] M. A. Ferrag, L. Maglaras, S. Moschoyiannis, and H. Janicke, "Deep learning for cyber security intrusion detection: Approaches, datasets, and comparative study," *Journal of Information Security and Applications*, vol. 50, 2020.

\[7\] R. Vinayakumar *et al.*, "Deep learning approach for intelligent intrusion detection system," *IEEE Access*, vol. 7, pp. 41525–41550, 2019.

\[8\] C. Yin, Y. Zhu, J. Fei, and X. He, "A deep learning approach for intrusion detection using recurrent neural networks," *IEEE Access*, vol. 5, pp. 21954–21961, 2017.

\[9\] F. Farahnakian and J. Heikkonen, "A deep auto-encoder based approach for intrusion detection system," in *Proc. ICACT*, 2018, pp. 178–183.

\[10\] B. McMahan, E. Moore, D. Ramage, S. Hampson, and B. A. y Arcas, "Communication-efficient learning of deep networks from decentralized data," in *Proc. AISTATS*, 2017, pp. 1273–1282.
"""


def make_docx(out_path):
    with tempfile.TemporaryDirectory() as tmp:
        make_figure(os.path.join(tmp, "fig_accuracy.png"))
        md = os.path.join(tmp, "paper.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write(MARKDOWN)
        raw = os.path.join(tmp, "raw.docx")
        subprocess.run(
            ["pandoc", md, "-f", "markdown", "-o", raw, "--resource-path", tmp],
            check=True,
        )
        # Make it look like a typical author manuscript: plain "Normal" style,
        # a big centred title, centred author block, numbered captions as text.
        doc = Document(raw)
        for i, p in enumerate(doc.paragraphs):
            if p.style.name in ("First Paragraph", "Body Text", "Compact"):
                p.style = doc.styles["Normal"]
            if i == 0:
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                for r in p.runs:
                    r.font.size = Pt(16)
            if 1 <= i <= 4:
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        doc.save(out_path)


LATEX_MAIN = r"""\documentclass[11pt]{article}
\usepackage{amsmath,amssymb}
\usepackage{graphicx}
\usepackage{booktabs}
\usepackage{authblk}
\usepackage[numbers]{natbib}
\usepackage{hyperref}
\newcommand{\R}{\mathbb{R}}
\DeclareMathOperator{\softmax}{softmax}

\title{Federated Anomaly Detection for Smart Grid Telemetry\\ Using Graph Neural Networks}
\author[1]{Layla H. Mahmood}
\author[1,2]{Omar A. Saleh\thanks{Corresponding author: omar.saleh@uomustansiriyah.edu.iq}}
\author[2]{Maria Garcia}
\affil[1]{Department of Electrical Engineering, Mustansiriyah University, Baghdad, Iraq}
\affil[2]{Department of Telematics, Universidad Carlos III de Madrid, Leganés, Spain}
\date{}

\begin{document}
\maketitle

\begin{abstract}
Smart grids generate large volumes of telemetry that must be screened for anomalies
without moving raw data off substations. We propose a federated graph neural network
that learns the grid topology locally and shares only model updates. On a public
benchmark the method improves the F1-score by 4.2 points over centralized baselines.
\end{abstract}

\noindent\textbf{Keywords:} smart grid; anomaly detection; federated learning; graph neural networks

\section{Introduction}\label{sec:intro}
Anomaly detection in power systems has a long history~\cite{chandola2009anomaly}.
Federated learning~\cite{mcmahan2017communication} keeps data local, and graph neural
networks~\cite{kipf2017semi} capture the grid topology.

\section{Method}
Each substation $k$ holds a graph $G_k=(V_k,E_k)$ with features $X_k\in\R^{n\times d}$.
The local update is
\begin{equation}
  H^{(l+1)} = \sigma\!\left(\tilde{D}^{-1/2}\tilde{A}\tilde{D}^{-1/2} H^{(l)} W^{(l)}\right),
  \label{eq:gcn}
\end{equation}
and the output is $\hat{y}=\softmax(H^{(L)})$. Equation~\eqref{eq:gcn} is applied for $L=2$ layers.

\begin{figure}[htbp]
  \centering
  \includegraphics[width=0.8\linewidth]{figures/loss.png}
  \caption{Federated training loss across communication rounds.}
  \label{fig:loss}
\end{figure}

\section{Results}
Table~\ref{tab:res} summarises the results; Fig.~\ref{fig:loss} shows convergence.
\begin{table}[htbp]
  \centering
  \caption{F1-score on the benchmark.}
  \label{tab:res}
  \begin{tabular}{lcc}
    \toprule
    Method & F1 & Rounds \\
    \midrule
    Centralized GCN & 0.871 & -- \\
    FedAvg MLP & 0.842 & 120 \\
    Proposed & 0.913 & 80 \\
    \bottomrule
  \end{tabular}
\end{table}

\section{Conclusion}
The federated GNN detects anomalies accurately while keeping data on substations.

\section*{Acknowledgments}
This work was supported by the Iraqi Ministry of Electricity.

\bibliographystyle{unsrtnat}
\bibliography{refs}
\end{document}
"""

LATEX_BIB = r"""@article{chandola2009anomaly,
  title   = {Anomaly detection: A survey},
  author  = {Chandola, Varun and Banerjee, Arindam and Kumar, Vipin},
  journal = {ACM Computing Surveys},
  volume  = {41},
  number  = {3},
  pages   = {1--58},
  year    = {2009}
}
@inproceedings{mcmahan2017communication,
  title     = {Communication-efficient learning of deep networks from decentralized data},
  author    = {McMahan, Brendan and Moore, Eider and Ramage, Daniel and Hampson, Seth and y Arcas, Blaise Aguera},
  booktitle = {Proceedings of AISTATS},
  pages     = {1273--1282},
  year      = {2017}
}
@inproceedings{kipf2017semi,
  title     = {Semi-supervised classification with graph convolutional networks},
  author    = {Kipf, Thomas N. and Welling, Max},
  booktitle = {Proceedings of ICLR},
  year      = {2017}
}
"""


def make_latex_zip(out_path):
    with tempfile.TemporaryDirectory() as tmp:
        fig = os.path.join(tmp, "loss.png")
        f, ax = plt.subplots(figsize=(5, 2.8), dpi=150)
        rounds = list(range(0, 81, 4))
        ax.plot(rounds, [1.4 * (0.96 ** r) + 0.18 for r in rounds])
        ax.set_xlabel("Communication round")
        ax.set_ylabel("Loss")
        ax.spines[["top", "right"]].set_visible(False)
        f.tight_layout()
        f.savefig(fig)
        plt.close(f)
        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manuscript/main.tex", LATEX_MAIN)
            z.writestr("manuscript/refs.bib", LATEX_BIB)
            z.write(fig, "manuscript/figures/loss.png")


if __name__ == "__main__":
    make_docx(os.path.join(HERE, "sample_paper.docx"))
    make_latex_zip(os.path.join(HERE, "sample_latex.zip"))
    print("samples written to", HERE)
