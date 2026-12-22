# Dicionário de Ortologia Fúngica (v1.0.0)

Aplicativo local, portátil, reprodutível e auditável para **anotação funcional comparativa em 4 níveis de confiança, mapeamento de ortologia bidirecional (RBH) e comparação de contrastes/camadas estatísticas** em proteômica e transcriptômica de fungos patogênicos.

---

## Sumário
1. [Espécies, Bancos e Versões Incluídos (v1.0.0)](#1-espécies-bancos-e-versões-incluídos-v100)
2. [Instalação, Abertura e Desinstalação (1 Clique, 100% Portátil)](#2-instalação-abertura-e-desinstalação-1-clique-100-portátil)
3. [Arquitetura de Arquivos e Proteção dos Seus Dados](#3-arquitetura-de-arquivos-e-proteção-dos-seus-dados)
4. [Metodologia Científica: Conceitos e a Escada de Confiança em 4 Níveis](#4-metodologia-científica-conceitos-e-a-escada-de-confiança-em-4-níveis)
5. [Manual Completo de Uso (Aba por Aba)](#5-manual-completo-de-uso-aba-por-aba)
   - [Barra Global Superior](#barra-global-superior-contexto-ativo)
   - [Aba 1 — Explorar & Buscar](#aba-1--explorar--buscar)
   - [Aba 2 — Projetos & Importar](#aba-2--projetos--importar)
   - [Aba 3 — Anotar Lista & Excel (Uso Pontual)](#aba-3--anotar-lista--excel-uso-pontual)
   - [Aba 4 — Comparar (Matriz, Scatterplot e Inversões)](#aba-4--comparar-matriz-scatterplot-e-inversões)
   - [Aba 5 — Guia & Glossário](#aba-5--guia--glossário)
   - [Aba 6 — Sobre & Atualizações](#aba-6--sobre--atualizações)
6. [Uso via Linha de Comando (CLI) e Testes Automatizados](#6-uso-via-linha-de-comando-cli-e-testes-automatizados)
7. [Publicação no GitHub e Manutenção](#7-publicação-no-github-e-manutenção)
8. [Como Citar, Licenças e Avisos Legais](#8-como-citar-licenças-e-avisos-legais)

---

## 1. Espécies, Bancos e Versões Incluídos (v1.0.0)

A Release `v1.0.0` (schema `1.0.0`, pacote `dicionario_ortologia_bancos_v1.0.0.zip`, ~32,5 MB compactado / ~109,5 MB em disco) distribui três bancos pré-compilados e auditados por SHA-256:

| Espécie-alvo | Proteome ID (TaxID) | Proteínas | Reviewed / Unreviewed (UniProt) | *Uncharacterized* | Membrana (TM ≥ 1) | Aliases indexados | Painel de referências (N2) | eggNOG (N3) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| ***Paracoccidioides brasiliensis* Pb18** | `UP000001628` (`502780`) | 8.398 | 53 / 8.345 | 2.559 | 1.047 | 8.533 (`PADG_*`, genes) | 6 espécies | 7.509 (`emapper-2.1.13`, sem GO) |
| ***Sporothrix brasiliensis* 5110** | `UP000031575` (`1398154`) | 9.091 | 0 / 9.091 | 1.771 | 1.459 | 9.190 (`SPBR_*`, genes) | 9 espécies | Opcional (N1, N2 e N4 ativos) |
| ***Candida albicans* SC5314** | `UP000000559` (`237561`) | 6.028 | 1.198 / 4.830 | 862 | 1.030 | 23.480 (`orf19.*`, `CaO19.*`, `CAALFM_*`) | 7 espécies | Opcional (N1 já amplamente curado) |

### Painéis Filogenéticos de Referência (todos *Reference proteomes* oficiais do UniProtKB)
- **Pb18 (6 referências):** *Histoplasma capsulatum* G186AR (`UP000001631`, 5.922 pares `1:1`), *Aspergillus nidulans* FGSC A4 (`UP000000560`, 5.099 `1:1`), *Aspergillus fumigatus* Af293 (`UP000002530`, 5.281 `1:1`), *Cryptococcus neoformans* H99 (`UP000010091`, 2.588 `1:1`), *Saccharomyces cerevisiae* S288C (`UP000002311`, 2.199 `1:1`), *Candida albicans* SC5314 (`UP000000559`, 2.569 `1:1`).
- **Sb5110 (9 referências):** *Sporothrix schenckii* ATCC 58251 (`UP000018087`, 8.039 `1:1`), *Neurospora crassa* OR74A (`UP000001805`, 5.236 `1:1`), *P. brasiliensis* Pb18 (`UP000001628`, 4.275 `1:1`), *H. capsulatum* (`UP000001631`), *A. fumigatus* (`UP000002530`), *A. nidulans* (`UP000000560`), *C. albicans* (`UP000000559`), *S. cerevisiae* (`UP000002311`), *C. neoformans* (`UP000010091`).
- **Calbicans (7 referências):** *S. cerevisiae* (`UP000002311`, 2.998 `1:1`), *P. brasiliensis* Pb18 (`UP000001628`, 2.680 `1:1`), *S. brasiliensis* 5110 (`UP000031575`, 2.507 `1:1`), *H. capsulatum* (`UP000001631`), *A. fumigatus* (`UP000002530`), *A. nidulans* (`UP000000560`), *C. neoformans* (`UP000010091`).

> **Nota biológica (Clado CTG):** *Candida albicans* traduz o códon `CUG` como Serina (tabela genética 12). Este aplicativo utiliza exclusivamente o proteoma proteico já traduzido oficialmente pelo UniProt/CGD, evitando erros de tradução padrão.

---

## 2. Instalação, Abertura e Desinstalação (1 Clique, 100% Portátil)

### Instalar e Abrir no Windows (recomendado para o laboratório)
1. Baixe o repositório no GitHub (**Code → Download ZIP** e extraia, ou `git clone`) para uma **pasta local do Windows** (ex.: `C:\Users\SeuNome\Desktop\dicionario_ortologia`).
   > **Atenção:** não execute os arquivos `.bat` diretamente de dentro de um caminho de rede ou WSL (`\\wsl.localhost\...`), pois o `cmd.exe` do Windows não suporta caminhos UNC e cai em `C:\Windows`. Se o repositório estiver no WSL, copie a pasta para o Windows ou use `bash abrir_dicionario.sh` no terminal Linux/WSL.
2. Dê **duplo-clique em `INSTALAR_E_ABRIR.bat`**.
   - **Na 1ª execução (~30–60 s):** detecta Python 3.10+ local; se o computador **não tiver Python instalado**, baixa automaticamente o executável portátil **`uv.exe`** (~12 MB) e o **Python 3.12 portátil** confinados dentro da própria pasta (`.tools\python`, `.tools\cache` e `.venv\`), **sem permissão de administrador, sem mexer no `PATH` e sem gravar nada no Registro ou em `%APPDATA%`**.
   - Em seguida, instala as dependências Python, baixa e valida os 3 bancos `.sqlite` da Release oficial (se `data/` estiver vazio) e **abre o navegador automaticamente em `http://127.0.0.1:8765`**.
   - **Nas vezes seguintes:** abre em ~2 segundos!
   - Para abrir em outra porta (ex.: `8770`), execute via prompt: `INSTALAR_E_ABRIR.bat 8770`.

### Instalar e Abrir no Linux / WSL / macOS
```bash
bash abrir_dicionario.sh          # porta padrão 8765
bash abrir_dicionario.sh 8770     # porta personalizada
```
Na 1ª execução cria `.venv/`, instala o pacote, obtém os bancos (se configurado) e abre o navegador. Para encerrar o servidor, pressione `Ctrl+C` no terminal (ou feche a janela preta no Windows).

### Desinstalar, Reinstalar do Zero ou Limpar Projetos
Como o aplicativo é **100% portátil**, nada é gravado fora da pasta dele:
- **Remover apenas projetos/contrastes dentro da interface:** na aba **Projetos & Importar**, clique em **Excluir** (em um contraste específico) ou em **Limpar todos (esta espécie)** — os bancos de ortologia não são alterados.
- **Limpar ambiente/bancos ou desinstalar completamente:** feche a janela do servidor e execute **`DESINSTALAR.bat`** (duplo-clique no Windows) ou **`bash desinstalar.sh`** (Linux/WSL/macOS):
  - **Opção `[1]` — Limpar ambiente e bancos (Recomendado):** remove `.venv/`, `.tools/`, `work_species/`, caches e **todos os bancos em `data/*.sqlite`** (incluindo espécies extras que você tenha adicionado localmente), **preservando integralmente `projetos/` e `saidas/`**. Útil para liberar espaço (~150–300 MB) ou reinstalar do zero com `INSTALAR_E_ABRIR.bat`.
  - **Opção `[2]` — Limpeza TOTAL:** exige digitar exatamente **`APAGAR TUDO`** e remove tudo acima **mais** `projetos/` e os arquivos gerados em `saidas/`. Depois disso, basta apagar a pasta do aplicativo no gerenciador de arquivos para removê-lo completamente.
  - **Opção `[0]` — Cancelar:** não altera nenhum arquivo.

---

## 3. Arquitetura de Arquivos e Proteção dos Seus Dados

O aplicativo separa fisicamente **conhecimento de referência** (compartilhável) de **dados experimentais do pesquisador** (privados):

```text
dicionario_ortologia/
├── data/
│   ├── *_dicionario_v1.0.sqlite          # SOMENTE LEITURA (mode=ro): proteoma, ortologia, eggNOG
│   ├── *_dicionario_v1.0_manifesto.json  # Auditoria SHA-256 de todos os insumos do build
│   └── .installed_release.json           # Controle local da Release instalada (ignorado no Git)
├── projetos/
│   └── projetos.sqlite                   # LEITURA/ESCRITA (privado, no .gitignore): seus contrastes + cache Nível 4
├── saidas/
│   ├── figuras/                          # Gráficos exportados (.svg vetorial e .png 300 DPI)
│   └── tabelas/                          # Planilhas Excel auditadas (.xlsx)
├── configs/                              # Manifestos YAML por espécie + release_sources.json
├── INSTALAR_E_ABRIR.bat / abrir_dicionario.sh
└── DESINSTALAR.bat      / desinstalar.sh
```

- **Segurança garantida:** atualizar os bancos pela Release (ou reconstruí-los) **nunca apaga `projetos/projetos.sqlite`** nem suas figuras/tabelas em `saidas/`.
- **Privacidade:** `projetos/`, `saidas/*.*` e `data/*.sqlite` estão no `.gitignore`; os bancos distribuídos na Release têm **0 experimentos** e **0 hits pré-congelados em `deep_discovery`**.

---

## 4. Metodologia Científica: Conceitos e a Escada de Confiança em 4 Níveis

### Conceitos Biológicos Essenciais

| Conceito | Definição simples | Por que importa na interpretação? | Exemplo verificado no banco |
|---|---|---|---|
| **Homólogos** | Proteínas com ancestral evolutivo comum (termo guarda-chuva). | Inclui tanto ortólogos quanto parálogos. | Superfamílias de quinases MAPK, transportadores ABC, ligases HECT. |
| **Ortólogos (`1:1`)** | Homólogos separados por **especiação** (mesmo gene ancestral em espécies diferentes). | Maior chance de conservar função principal (mas fatores de transcrição podem trocar de regulon!). | `ARO1` ou `ERG2` mantendo relação `1:1` entre espécies. |
| **Parálogos (`ambíguo` / `família`)** | Homólogos surgidos por **duplicação gênica** dentro de uma linhagem. | Frequentemente divergem em substrato, regulação ou compartimento celular. | `CYP51A/CYP51B` em *Aspergillus*/*Histoplasma* (`ambíguo` contra `ERG11` de *C. albicans*); ligases HECT `TOM1/HUWE1` vs. `Rsp5`. |
| **Homônimos** | **Mesma sigla** usada em espécies diferentes para proteínas completamente distintas! | Transferir função só pela sigla produz erros graves de interpretação. | `atrR` (**fator de transcrição** regulador de bombas ABC em *A. fumigatus* `Q4WI89` / *A. nidulans* `Q5B4H2`) vs. `ATRR` (**glicina betaína redutase** em *A. nidulans* `A0A1U8QWA2`). Na anotação em lote, ambas as candidatas são devolvidas com alerta explícito. |

### A Escada de Confiança em 4 Níveis (Ordem Estrita na Busca: N1 → N2 → N3 → N4)

1. **Nível 1 — Anotação UniProt (`reviewed`/Swiss-Prot vs. `unreviewed`/TrEMBL):**
   - Traz acesso primário, locus tag, sinônimos completos (`protein_aliases`, incluindo `CaO19.*` ↔ `orf19.*` em *C. albicans*), descrição UniProt, termos GO UniProt, comprimento, hélices transmembrana (TM), peptídeo sinal, regiões desordenadas e domínios Pfam/InterPro.
   - **Atenção:** confira sempre o selo **`reviewed`** (curadoria manual Swiss-Prot) vs. **`unreviewed`** (anotação automática TrEMBL). Em fungos não-modelo quase todo o proteoma é TrEMBL (ex.: 53/8.398 *reviewed* no Pb18; 0/9.091 em *S. brasiliensis*).
2. **Nível 2 — Ortologia Bidirecional RBH (DIAMOND 2.2.9 `--ultra-sensitive`):**
   - Cada proteoma-alvo é alinhado nos dois sentidos (alvo → referência e referência → alvo) com `diamond blastp --ultra-sensitive --evalue 1e-5 --max-target-seqs 25`.
   - Critérios matemáticos exatos das **5 classes**:
     - **`1:1`** — Melhor hit recíproco nos dois sentidos, cobertura do alinhamento ≥ 50% na query **e** no subject (`length / qlen ≥ 0,5` e `length / slen ≥ 0,5`), e 2º melhor hit com *bitscore* < 90% do 1º (sem empate).
     - **`1:1 parcial`** — Recíproco nos dois sentidos (sem parálogo próximo ≥ 90%), mas cobertura < 50% em alguma das sequências (típico de proteínas multidomínio ou truncadas).
     - **`ambíguo`** — Recíproco nos dois sentidos, porém o 2º melhor hit atinge *bitscore* ≥ 90% do 1º (ou há empate no topo em qualquer direção) — forte sinal de **parálogos próximos**.
     - **`família`** — Hit unilateral com `e-value ≤ 1e-5`, mas **não recíproco** (a proteína da referência prefere outro gene do organismo-alvo).
     - **`sem hit`** — Nenhum alinhamento abaixo de `e-value = 1e-5`. **Nunca interprete `sem hit` como prova de ausência do gene!** Proteínas pequenas, intrinsecamente desordenadas ou muito divergentes escapam do alinhamento por sequência e devem ser investigadas no **Nível 4**.
   - **Prioridade na busca:** o Nível 2 sempre aparece *antes* de palpites do Nível 3 (por exemplo, buscar `RIM101` no Pb18 devolve primeiro o ortólogo real `C1FYT8` / `PADG_00964`, de 429 aa, antes de hits curtos do eggNOG).
3. **Nível 3 — Anotação Putativa (eggNOG-mapper v2, gênero-alvo excluído):**
   - Quando carregado na espécie (presente no Pb18: `emapper-2.1.13` / `eggNOG 5.0.2`), é rodado com `--excluded_taxa <taxid_genero>` (no Pb18, `38946` = *Paracoccidioides*) para impedir anotação circular a partir de sequências automáticas do próprio gênero.
   - Fornece pistas exploratórias de `Preferred_name`, categoria COG, descrição e PFAMs.
   - **Governança de GO:** os termos GO do eggNOG são **bloqueados da camada primária** (`import_go = false`) porque o controle positivo no Pb18 apresentou precisão `0,525 < 0,60`.
4. **Nível 4 — Descoberta (InterPro HMM + InterPro-N Deep Learning + 3D):**
   - Para proteínas *Uncharacterized* ou `sem hit`, o botão **Investigar ao vivo (InterPro HMM + InterPro-N DL)** consulta a API oficial do EMBL-EBI sob demanda e grava o cache no seu `projetos/projetos.sqlite` (sem alterar o dicionário RO).
   - Predições de deep learning (**InterPro-N**) são sinalizadas visualmente como *hipótese computacional a validar*, acompanhadas de links diretos para **UniProt**, **InterPro** (`reviewed`/`unreviewed`), **AlphaFold DB 3D** e **Foldseek 3D** (busca estrutural quando a sequência já divergiu demais).

---

## 5. Manual Completo de Uso (Aba por Aba)

### Barra Global Superior (Contexto Ativo)
Presente em todas as abas:
- **Espécie / Banco:** alterna instantaneamente entre Pb18, *S. brasiliensis* 5110, *C. albicans* SC5314 ou qualquer banco extra adicionado em `data/`.
- **Contraste ativo** e **Camada estatística:** escolhe qual experimento/camada de `projetos.sqlite` será sobreposto na busca e no Cartão da Proteína (ou selecione **Somente Dicionário (sem experimento)** para navegar apenas no dicionário biológico).

---

### Aba 1 — Explorar & Buscar
- **Busca inteligente (`N1 → N2 → N3 → FTS5`):** digite um acesso UniProt (`C1FYT8`, `P10613`), locus/ORF (`PADG_00964`, `SPBR_00181`, `orf19.922`, `CaO19.922`, `CAALFM_C500660CA`), nome de gene de fungo-modelo (`ERG2`, `ERG11`, `RIM101`, `HOG1`, `OLE1`, `ATRR`) ou palavra-chave em inglês (`peroxiredoxin`, `chitin`).
- **Painel de correspondência direta nas referências:** quando você busca o símbolo de um gene de fungo-modelo, uma caixa no topo mostra exatamente quais proteínas-alvo casam com qual espécie de referência (expondo homônimos e parálogos logo na entrada).
- **Filtros rápidos combináveis:**
  - *Somente Uncharacterized* (prioriza proteínas sem função no Nível 1);
  - *Membrana (TM ≥ 1)* (proteínas com ≥ 1 hélice transmembrana);
  - *Somente significativas* (no contraste/camada ativos);
  - *Sem hit em leveduras-modelo (Sc / Ca)* (sem hit em *S. cerevisiae* **e** em *C. albicans*: proteínas divergentes/específicas de fungos filamentosos ou patógenos).
- **Cartão de 4 Níveis (painel direito):** ao clicar em qualquer proteína da lista, exibe os 4 níveis completos, todos os contrastes experimentais onde ela foi detectada e **alertas automáticos de rigor bioquímico**:
  - *Proteína integral de membrana (TM ≥ 1):* alerta sobre possível viés de extração diferencial em proteômica de lisado total;
  - *Relação não-1:1 / parálogo próximo:* alerta para checar a razão `2º/1º bitscore` antes de transferir função;
  - *p-valor nominal (não ajustado):* alerta quando a camada veio de p-valor sem correção FDR/BH;
  - *Poucos precursores:* alerta para quantificação baseada em poucos peptídeos/precursores;
  - *Sem hit nas referências:* indica investigação no Nível 4 (InterPro-N / AlphaFold / Foldseek).

---

### Aba 2 — Projetos & Importar
Permite importar **seus próprios resultados de proteômica ou transcriptômica** para `projetos/projetos.sqlite` e vinculá-los ao dicionário da espécie ativa.

- **Formatos aceitos:** `.tsv`, `.csv` (padrão com vírgula **ou** CSV brasileiro com `;` e vírgula decimal `,`), `.txt` e `.xlsx` (**incluindo arquivos Excel com várias abas**: um seletor de abas aparece automaticamente para escolher qual planilha importar ou anotar, pulando abas de capa/resumo quando detectadas).
- **Perfis suportados:** proteômica DIA/DDA (limma, limpa, Spectronaut, DIA-NN, MaxQuant, Perseus) e RNA-seq (DESeq2, edgeR, limma-voom). O aplicativo inspeciona o cabeçalho e sugere automaticamente as colunas de ID, `log2FC`, significância (`adj.P.Val`/`padj`/`q-value`/`-Log p-value`), status e precursores.
- **Como organizar projetos, contrastes e camadas:**
  - **Criar novo Contraste:** informe *Nome do projeto*, *Nome do contraste* (ex.: `Estresse Osmótico 2h`), *Condição teste* (`log2FC > 0`), *Condição controle* (`log2FC < 0`) e o nome da *Camada* (ex.: `limma`, `deseq2`, `perseus`). Esses rótulos aparecem automaticamente nos títulos dos gráficos!
  - **Anexar nova camada a um contraste existente:** selecione um contraste já salvo no seletor superior para adicionar uma segunda camada estatística ao mesmo experimento (ex.: comparar `limma` vs. `limpa`, ou proteômica vs. RNA-seq do mesmo tratamento).
- **Proteções contra erros silenciosos:**
  - **Espécie ou coluna de ID errada (0 proteínas mapeadas):** recusado com erro claro (HTTP 400) — nunca cria experimento vazio;
  - **Coluna numérica só com texto em `logFC` ou `adjP`:** recusado com HTTP 400 (valores parcialmente ausentes geram aviso explícito);
  - **Duplicatas (múltiplos *protein groups* na mesma proteína):** deduplicação determinística reportada (mantém menor `adj_p`; em empate, maior `|logFC|`);
  - **Reenvio da mesma camada no mesmo contraste:** substitui integralmente as linhas antigas (sem misturar rodadas);
  - **Reimportação do mesmo arquivo como novo contraste:** evita colisão silenciosa gerando novo ID com aviso;
  - **Contaminantes e decoys:** filtro opcional ativado por padrão para remover `REV__`, `CON__` e `cRAP`;
  - **Perseus (`-Log p-value`):** conversão automática `-log10(p) → p` com alerta explícito de que se trata de p-valor nominal (não ajustado) quando aplicável.
- **Gerenciamento de projetos salvos:** a tabela à direita lista todos os contrastes da espécie com botões **Ativar**, **Excluir** (individual) e **Limpar todos (esta espécie)**.

---

### Aba 3 — Anotar Lista & Excel (Uso Pontual)
Ideal para **consultas rápidas** sem alterar os projetos salvos em `projetos.sqlite`:
1. **Colar lista de IDs ou símbolos de genes** (um por linha — aceita acessos, locus/ORF e genes de fungos-modelo) **ou**
2. **Subir uma planilha avulsa** (`.tsv`, `.csv`, `.xlsx`) — todas as colunas originais da planilha são preservadas ao lado das colunas dos 4 Níveis.
- **Atenção automática a homônimos e termos parciais:**
  - Se um nome de gene de referência corresponder a ≥ 2 proteínas distintas (ex.: `ATRR` no Pb18), **todas as candidatas são devolvidas** com `modo_match = via_referencia_homonimo`, espécie, classe RBH e banner de alerta;
  - Se um termo não tiver match exato (ex.: `CYP51` no Pb18), permanece marcado como `nao_encontrado`, mas exibe sugestões da busca textual FTS5 com botão direto para **Explorar & Buscar**.
- **Exportar Excel Auditado (`.xlsx`):** gera uma planilha formatada com **3 abas**:
  1. `LEIA_PROVENIENCIA` (espécie, versão do app/banco, SHA-256 do dicionário, data, contexto);
  2. `Tabela_Completa` (colunas agrupadas por cor: `N1_`, `N2_`, `N3_`, `N4_` e `EXP_`, se você marcar a opção de anexar o contraste ativo);
  3. `Uncharacterized_Prioritarias` (recorte automático das proteínas *Uncharacterized* para triagem rápida).
  - O arquivo é baixado pelo navegador **e** salvo automaticamente em `saidas/tabelas/`.

---

### Aba 4 — Comparar (Matriz, Scatterplot e Inversões)

Esta aba cruza **quaisquer dois pares `(Contraste, Camada)`** salvos em `projetos.sqlite` para a espécie ativa — seja para auditar dois métodos estatísticos no mesmo experimento (ex.: `limma` vs. `limpa`), seja para comparar condições biológicas diferentes ou integrar proteômica × RNA-seq.

#### 1. Matriz de Correlação (Pearson *r*)
- No topo da aba, quando há ≥ 2 camadas ou contrastes importados, o aplicativo calcula automaticamente a matriz de correlação de Pearson (*r*) entre todas as trilhas (até 12 simultâneas).
- Cada célula exibe **`r`**, o número de proteínas **compartilhadas (`n`)** com `log2FC` numérico nos dois lados e o total de **inversões significativas (`inv`)**, colorida por faixa (`r ≥ 0,85` verde forte; `0,60–0,84` verde claro; `0,30–0,59` amarelo; `-0,30–0,29` neutro; `< -0,30` vermelho).
- **Clique em qualquer célula da matriz** para carregar imediatamente aquele par no scatterplot e na tabela abaixo.

#### 2. Métricas de Resumo (KPIs) e o que Esperar
| Métrica | Como é calculada | O que esperar na prática |
|---|---|---|
| **Compartilhadas (com `logFC`)** | Proteínas quantificadas com `log2FC` válido em A **e** em B. | Define a base do scatterplot e do `r`. Proteínas exclusivas de um lado aparecem na tabela (se *Somente compartilhadas* estiver desmarcado). |
| **Correlação de Pearson (*r*)** | Correlação linear entre `log2FC_A` e `log2FC_B` nas proteínas compartilhadas. | **Mesmo experimento / métodos distintos** (ex. `limma` vs. `limpa`): espere `r` alto (`> 0,85`). **Condições biológicas distintas ou Proteômica × RNA-seq:** `r` costuma ser moderado/baixo (ou até negativo em respostas opostas). |
| **Mesma direção de `logFC` (%)** | Percentual de proteínas compartilhadas com mesmo sinal (`+ / +` ou `- / -`). | Mede concordância direcional global mesmo quando a magnitude absoluta do fold-change muda entre métodos. |
| **Inversões (ambos sig.)** | Proteínas com **sinais opostos** de `log2FC` (`+` em A e `-` em B, ou vice-versa) **E significativas em ambos os lados** (`status` em `Increased`, `Decreased`, `Up`, `Down` ou `Significant`). | **Mesmo experimento / métodos distintos:** espere `0` (ou raríssimas inversões que merecem auditoria imediata por imputação ou poucos precursores). **Condições distintas / multi-ômica:** aponta candidatos prioritários de regulação oposta ou controle pós-transcricional! |

#### 3. Scatterplot Interativo, Filtros e Exportação em Alta Resolução
- **Leitura visual do gráfico:** eixo X = `log2FC` do Lado A; eixo Y = `log2FC` do Lado B; linhas tracejadas em `x = 0`, `y = 0` e diagonal `y = x`. Pontos em destaque vermelho sinalizam **inversões significativas**.
- **Filtros combináveis** (atualizam a tabela mantendo o contexto do par):
  - Busca textual (acesso, locus, descrição ou nome eggNOG);
  - *Significativas ou Inversões* (ativo por padrão para focar no sinal relevante);
  - *Somente compartilhadas* / *Somente inversões* / *Somente Uncharacterized* / *Membrana (TM ≥ 1)*;
  - Corte mínimo de **`|logFC|`** (`0`, `0,58` ≈ 1,5×, `1,00` = 2×, `1,50` ≈ 2,8× — aplicado ao maior `|logFC|` entre A e B).
- **Inspeção imediata:** clique em qualquer linha da tabela (ou ponto) para abrir o **Cartão de 4 Níveis** em um modal sem sair da aba Comparar.
- **Rótulos & Exportação para artigo:** escolha quais pontos rotular no gráfico (*Inversões*, *Top 8*, *Personalizado* por lista de IDs ou *Nenhum*) e clique em **Salvar SVG (vetorial)** ou **Salvar PNG (300 DPI)**. As figuras são baixadas no navegador **e** salvas automaticamente em `saidas/figuras/`.

---

### Aba 5 — Guia & Glossário
Resumo visual sempre acessível dentro do próprio aplicativo sobre homólogos, ortólogos, parálogos, homônimos, classes RBH e Escada de Confiança.

---

### Aba 6 — Sobre & Atualizações
- **Painel de KPIs e Cobertura Filogenética:** mostra contagens reais do banco ativo (`reviewed/unreviewed`, *Uncharacterized*, TM, GO UniProt, resgate por eggNOG, cache Nível 4) e a matriz completa das 5 classes RBH para cada espécie de referência.
- **Auditoria & Pasta de Saídas:** exibe versão do app/schema, data UTC do build, comando DIAMOND usado, auditoria do eggNOG (`--excluded_taxa` verificado e status do GO) e caminhos exatos de `projetos.sqlite` e `saidas/`.
- **Atualização de bancos com 1 clique (zero linha de comando):**
  - **Verificar nova Release (GitHub):** consulta `releases/latest` no repositório configurado em `configs/release_sources.json` e compara contra a versão realmente instalada em `data/.installed_release.json` (o aviso some automaticamente assim que você atualiza!).
  - **Baixar / Atualizar da Release:** baixa o `.zip`, valida integridade SHA-256 (pelo manifesto local ou pelo `digest` nativo do GitHub Releases, informando com transparência caso não haja hash de referência), substitui arquivos `.sqlite` obsoletos da mesma espécie e mantém `projetos/projetos.sqlite` intacto.
  - **Carregar pacote `.zip` local:** permite instalar bancos offline (pendrive / rede restrita).
  - **Status no UniProt (informativo):** compara o número local de proteínas contra a contagem real entregue hoje pelo UniProtKB (`X-Total-Results` + `X-UniProt-Release`).
  - *Nota de design:* a reconstrução via DIAMOND não fica exposta na UI para proteger os usuários contra sobrescritas sem eggNOG; apenas o mantenedor reconstrói via CLI ([MANUTENCAO.md](MANUTENCAO.md)) e publica uma nova Release.
- **Cartão "Como Citar os Bancos & Algoritmos" + Licenças:** links clicáveis para todos os DOIs verificados e botão **Copiar texto para Métodos** pronto para colar em manuscritos.

---

## 6. Uso via Linha de Comando (CLI) e Testes Automatizados

```bash
# Consulta rápida via terminal (sempre informa [Banco | Espécie] consultados)
.venv/bin/python -m dicionario_ortologia.cli.atlas_cli ERG2 --species pb18
.venv/bin/python -m dicionario_ortologia.cli.atlas_cli SPBR_00181 --species sb5110
.venv/bin/python -m dicionario_ortologia.cli.atlas_cli orf19.922 --species calbicans

# Rodar a suíte completa de testes automatizados
# (passa sem falhas mesmo logo após git clone, pulando testes de banco se data/ estiver vazio)
.venv/bin/pytest -v

# Smoke test ao vivo (sobe servidor em porta isolada 18770 e testa API + UniProtKB + InterPro-N)
.venv/bin/python tests/smoke_test_server.py
```

---

## 7. Publicação no GitHub e Manutenção

### Como publicar a Release `v1.0.0` (4 passos)
1. Crie um repositório vazio no GitHub (ex.: `dicionario-ortologia-fungica`).
2. Envie o código limpo (os bancos `.sqlite`, `projetos/` e `work_species/` já estão no `.gitignore`):
   ```bash
   git remote add origin https://github.com/<SEU_USUARIO>/<SEU_REPO>.git
   git push -u origin main
   ```
3. No GitHub, abra **Releases → Draft a new release** (tag `v1.0.0`) e anexe **`release_dist/dicionario_ortologia_bancos_v1.0.0.zip`** (~32,5 MB).
4. Em `configs/release_sources.json`, preencha **ambos** `"github_repo": "<SEU_USUARIO>/<SEU_REPO>"` **e** `"download_url"` (URL direta do `.zip` da Release), faça `git commit` e `git push`.

> **Manutenção, adição de novas espécies e registro de lições aprendidas:** veja [MANUTENCAO.md](MANUTENCAO.md) e [LICOES_APRENDIDAS.md](LICOES_APRENDIDAS.md).

---

## 8. Como Citar, Licenças e Avisos Legais

### Como Citar os Bancos e Algoritmos Utilizados
Ao publicar resultados obtidos com o **Dicionário de Ortologia Fúngica**, cite os recursos primários correspondentes aos níveis utilizados:

| Nível / Recurso | Referência Bibliográfica (DOI verificado) | Licença |
|---|---|---|
| **Nível 1 — UniProtKB** | The UniProt Consortium. *UniProt: the Universal Protein Knowledgebase in 2025*. *Nucleic Acids Research* (2025). DOI: [10.1093/nar/gkae1010](https://doi.org/10.1093/nar/gkae1010) | CC BY 4.0 |
| **Nível 2 — DIAMOND** (`--ultra-sensitive`) | Buchfink B, Reuter K, Drost HG. *Sensitive protein alignments at tree-of-life scale using DIAMOND*. *Nature Methods* **18**, 366–368 (2021). DOI: [10.1038/s41592-021-01101-x](https://doi.org/10.1038/s41592-021-01101-x) | GPL-3.0 |
| **Nível 3 — eggNOG-mapper v2 & eggNOG 5.0** *(quando carregado, ex. Pb18)* | Cantalapiedra CP et al. *eggNOG-mapper v2*. *Mol. Biol. Evol.* **38**(12), 5825–5829 (2021). DOI: [10.1093/molbev/msab293](https://doi.org/10.1093/molbev/msab293); Huerta-Cepas J et al. *eggNOG 5.0*. *NAR* **47**(D1), D309–D314 (2019). DOI: [10.1093/nar/gky1085](https://doi.org/10.1093/nar/gky1085) | AGPL-3.0 (software); banco eggNOG v5: ver termos do EMBL |
| **Nível 4 — InterPro & InterPro-N** | Blum M et al. *InterPro: the protein sequence classification resource in 2025*. *Nucleic Acids Research* **53**(D1), D444–D456 (2025). DOI: [10.1093/nar/gkae1082](https://doi.org/10.1093/nar/gkae1082) | Termos EMBL-EBI |
| **Nível 4 — AlphaFold2 & AlphaFold DB** *(links 3D)* | Jumper J et al. *Nature* **596**, 583–589 (2021). DOI: [10.1038/s41586-021-03819-2](https://doi.org/10.1038/s41586-021-03819-2); Varadi M et al. *NAR* **52**(D1), D368–D375 (2024). DOI: [10.1093/nar/gkad1011](https://doi.org/10.1093/nar/gkad1011) | CC BY 4.0 |
| **Nível 4 — Foldseek** *(links 3D)* | van Kempen M et al. *Fast and accurate protein structure search with Foldseek*. *Nature Biotechnology* **42**, 243–246 (2024). DOI: [10.1038/s41587-023-01773-0](https://doi.org/10.1038/s41587-023-01773-0) | GPL-3.0 |
| **Nomenclatura *C. albicans* (`orf19.*`/`CaO19.*`)** | Skrzypek MS et al. *The Candida Genome Database (CGD)*. *Nucleic Acids Research* **45**(D1), D592–D596 (2017). DOI: [10.1093/nar/gkw924](https://doi.org/10.1093/nar/gkw924) | Aberta (CGD/UniProt) |

### Licenças e Conformidade
- **Código-fonte deste aplicativo:** licenciado sob a **GNU General Public License v3.0 ou posterior (`GPL-3.0-or-later`)** — texto oficial completo em [LICENSE](LICENSE).
- **Dados biológicos, anotações derivadas e bibliotecas externas:** detalhados em [NOTICE](NOTICE) (incluindo o aviso transparente de que `pb18_dicionario_v1.0.sqlite` contém 7.509 anotações putativas derivadas do `eggNOG-mapper v2` / `eggNOG 5.0.2`, sem redistribuição do software ou do banco bruto do eggNOG).
- **Bibliotecas Python & `uv`:** Python (PSF), SQLite (Domínio Público), FastAPI / Uvicorn / openpyxl / PyYAML / pytest (MIT / BSD), pandas / httpx (BSD-3-Clause), uv (Apache-2.0 / MIT).
- **Compliance:** **nenhum arquivo ou dump do KEGG é incluído ou redistribuído**, e nenhum e-mail pessoal é enviado a APIs externas.
