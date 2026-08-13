# md-convert

Converte qualsiasi file in Markdown producendo **due output distinti** da un solo passaggio:

| Output | Dove | A cosa serve |
|---|---|---|
| **Fedele** | `~/Documents/md-convert/out/<nome>/` | Rilettura umana: immagini in `assets/`, tabelle, layout conservato |
| **LLM-ready** | vault Obsidian, `01 - Inbox/` | Ingestion: heading puliti, immagini sostituite dalle loro descrizioni, frontmatter compatibile con [kb-pipeline](../kb-pipeline) |

La nota nel vault viene raccolta dal run orario di `kb-pipeline` e finisce in Qdrant e Neo4j senza altri passaggi.

## Installazione

```bash
brew install pandoc ffmpeg
```

```bash
~/Documents/Projects/md-convert/scripts/setup.sh
```

`setup.sh` crea l'ambiente in `~/.venvs/md-convert` e mette il comando in `~/.local/bin/md-convert`.

> **L'ambiente sta fuori da `~/Documents` di proposito.** Quella cartella e' sincronizzata da
> iCloud Drive, che marca i file con il flag `hidden` e ne crea copie duplicate (`… 2.pth`).
> Python **salta i file `.pth` nascosti**, quindi un venv dentro iCloud perde l'installazione
> editabile a ogni sync e il comando muore con `No module named md_convert`.

Docling (tabelle e struttura nei PDF) e Whisper MLX (trascrizione sulla GPU Apple Silicon)
sono dipendenze normali: scaricano i rispettivi modelli al primo uso, non all'installazione.

Chiave OpenRouter in `.env`:

```bash
cp .env.example .env   # poi incolla OPENROUTER_API_KEY
```

Verifica dell'ambiente:

```bash
md-convert doctor
```

Quick Action nel Finder (tasto destro → Servizi → *Converti in Markdown*):

```bash
./scripts/install-quick-action.sh
```

## Uso

```bash
md-convert convert documento.pdf
```

```bash
md-convert convert ~/Downloads/materiali --recursive
```

```bash
md-convert convert https://esempio.it/articolo
```

Opzioni principali:

| Flag | Effetto |
|---|---|
| `-r, --recursive` | Scende nelle sottocartelle |
| `-f, --force` | Riconverte anche i file gia' fatti |
| `--no-llm` | Nessuna chiamata cloud: solo motori locali |
| `--no-vault` | Non scrive nel vault Obsidian |
| `--no-fidelity` | Non scrive l'output fedele |
| `--dry-run` | Elenca cosa verrebbe convertito |
| `--config PATH` | `config.toml` alternativo |

Ogni sorgente e' identificata dallo sha256 del contenuto: un rilancio salta i file
gia' convertiti, un file modificato viene riconvertito. Da CLI gli originali non
vengono mai spostati ne' toccati; l'unica eccezione e' la cartella di drop qui sotto,
dove archiviare l'originale e' il comportamento voluto.

## Cartella di drop

```bash
./scripts/install-watch.sh
```

Da quel momento tutto cio' che cade in `~/md-convert-inbox` viene convertito da solo.
L'originale finisce in `_convertiti/AAAA-MM/`, i falliti in `_falliti/` con accanto un
`.errore.txt` che dice cosa e' andato storto. L'arricchimento cloud e' attivo come nella CLI.

L'agent `launchd` scatta su evento (`WatchPaths`) e, come rete di sicurezza, ogni 15 minuti:
`WatchPaths` ogni tanto perde eventi (file arrivati a macchina addormentata, scritture
atomiche, sync). Tre accorgimenti tengono in piedi la cosa:

- un file toccato da meno di `settle_seconds` non viene preso: sarebbe un download a meta';
- se durante la passata ci sono file ancora in arrivo, la passata li **aspetta** fino a
  `max_settle_wait`, invece di lasciarli fermi fino al giro successivo;
- un lock non bloccante fa uscire subito le invocazioni sovrapposte, che con `WatchPaths`
  arrivano a raffica.

Latenza tipica dal drop alla nota nel vault: una ventina di secondi.

```bash
tail -f ~/Library/Logs/md-convert-watch.log
```

```bash
launchctl bootout gui/$UID/com.jack.md-convert-watch   # per fermarlo
```

Una passata a mano, senza launchd:

```bash
md-convert watch
```

## Motori

| Sorgente | Motore primario | Fallback |
|---|---|---|
| PDF nativo | Docling | PyMuPDF |
| PDF slide (landscape, poco testo) | PyMuPDF per slide + descrizione VLM del visivo | — |
| PDF scansionato | Vision.framework (OCR locale IT/EN) | VLM cloud sulle pagine che rendono poco |
| DOCX, ODT, RTF, EPUB, LaTeX | pandoc `--extract-media` | — |
| DOC legacy | textutil → pandoc | — |
| PPTX | python-pptx (slide, tabelle, note del relatore) | pandoc |
| XLSX, CSV | openpyxl / csv → tabelle Markdown | — |
| HTML, URL | trafilatura | pandoc |
| EML, MBOX | parser stdlib + trafilatura sul corpo HTML | — |
| Audio, video | ffmpeg → Whisper MLX, blocchi con timestamp | — |
| Immagini | Vision OCR + descrizione VLM | — |
| Testo, codice, JSON, sottotitoli | passthrough normalizzato | — |

Il router prova i motori in ordine: se il primo non e' disponibile o fallisce, passa al
successivo invece di far fallire il file.

## Cosa fa la versione LLM-ready

Il chunker di `kb-pipeline` splitta su H1–H3, unisce fino a 1500 caratteri e sopra 2400
taglia a caratteri. Quel taglio cieco spezzerebbe tabelle e paragrafi lunghi, quindi prima:

- le **tabelle** oltre la soglia vengono divise in parti che ripetono l'header;
- i **paragrafi** lunghi vengono divisi fra una frase e l'altra;
- la **gerarchia dei heading** viene resa contigua (niente salti di livello, un solo H1);
- le **immagini** significative diventano descrizioni testuali (ricercabili), le decorative spariscono;
- intestazioni, pie' di pagina e numeri di pagina ricorrenti vengono rimossi;
- gli **a capo tipografici** dell'OCR vengono ricomposti in paragrafi;
- le entita' HTML (`&gt;`, `&nbsp;`) vengono risolte.

Il frontmatter usa le chiavi canoniche che `kb_pipeline.normalize` riconosce
(`title`, `date`, `type`, `author`, `source`, `url`, `tags`, `topics`); le chiavi tecniche
(`lang`, `converter`, `source_hash`, `src_pages`, `fidelity_path`) finiscono in `extra`,
dove la pipeline le conserva senza interpretarle.

I `topics` sono emessi come wikilink su riga singola — `topics: ["[[Tema]]"]` — perche' e'
la forma da cui `kb-pipeline` estrae gli archi del grafo. Ogni topic generato viene prima
confrontato con i titoli delle note gia' nel vault: se la somiglianza supera
`enrich.topic_match_cutoff` viene agganciato a quella nota, per non riempire Neo4j di nodi
quasi-duplicati.

## Configurazione

`config.toml` nel progetto contiene i default. Per override per macchina:
`~/.config/md-convert/config.toml`, fuso per sezione sopra quello del progetto.

Voci che vale la pena toccare:

- `[llm]` — modelli OpenRouter: `text_model` e `vision_model` per il volume,
  `hard_model` per l'OCR di recupero sulle pagine difficili.
- `[images]` — soglie del filtro "immagine significativa" e tetto di descrizioni per documento.
- `[ocr] scanned_threshold_chars` — sotto quanti caratteri per pagina un PDF e' considerato scansionato.
- `[slides] describe_below_chars` — sotto quanto testo una slide viene descritta dal VLM.
- `[enrich]` — abstract, tag, topic e soglia di aggancio ai topic esistenti.

## Sviluppo e test

I comandi `uv` vanno eseguiti con l'ambiente esplicito, altrimenti uv ne ricrea uno dentro iCloud:

```bash
export UV_PROJECT_ENVIRONMENT="$HOME/.venvs/md-convert"
```

```bash
uv run pytest -q
```

## Note

- Con `--no-llm` (o senza chiave) tutto funziona in locale: si perdono descrizioni delle
  immagini, abstract, tag e topic, e l'OCR non ha rete di recupero sulle pagine difficili.
- Quanto costa un documento, in chiamate: **una** per l'arricchimento (titolo, abstract, tag,
  topic), **una per figura significativa**, **una per slide** nei PDF di sole slide, **una per
  pagina illeggibile** nelle scansioni. Le pagine di una scansione non vengono descritte come
  immagini: sarebbe una chiamata per pagina per riscrivere quello che l'OCR ha gia' letto.
  Con `[images] max_described_per_doc` e `[watch] max_files_per_run` metti un tetto.
- Gli `assets/` restano fuori dal vault: lo scanner di `kb-pipeline` indicizza solo `.md` e
  il vault e' su iCloud, dove non ha senso far sincronizzare le immagini estratte.
- Se compare `ModuleNotFoundError: No module named 'md_convert'`, l'ambiente e' finito
  dentro iCloud: rieseguire `scripts/setup.sh`.
