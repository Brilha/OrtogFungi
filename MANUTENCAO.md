# Guia de Manutenção — Dicionário de Ortologia Fúngica (v1.0)

Este guia documenta como manter os bancos atualizados, adicionar novas espécies e publicar novas versões no GitHub sem perder projetos de usuários nem expor dados não publicados.

---

## 1. Atualizar Bancos Sem Linha de Comando (Interface Web — Usuários Finais)
Para todos os usuários do laboratório (sem necessidade de DIAMOND ou terminal):
1. Abra o aplicativo (`INSTALAR_E_ABRIR.bat` em uma pasta local do Windows, ou `bash abrir_dicionario.sh` no Linux/macOS).
2. Vá na aba **Sobre & Atualizações**:
   - Clique em **Verificar nova Release (GitHub)** para checar automaticamente se o mantenedor publicou uma nova versão de bancos (`releases/latest`);
   - Clique em **Baixar / Atualizar da Release** para baixar o `.zip` oficial, validar SHA-256 e substituir versões antigas dos bancos (seus projetos em `projetos/projetos.sqlite` permanecem intactos);
   - Ou clique em **Carregar pacote `.zip` local** para instalar bancos offline a partir de um pendrive;
   - O botão **Status no UniProt (informativo)** mostra a contagem real de proteínas no UniProtKB (`X-Total-Results`) em comparação ao banco local.

> **Decisão de design:** A reconstrução via DIAMOND não fica exposta na interface web para evitar que usuários comuns sobrescrevam acidentalmente o banco do Pb18 sem as anotações eggNOG (Nível 3) ou executem alinhamentos longos sem necessidade. Apenas o mantenedor reconstrói via linha de comando (Seção 2) e publica o novo `.zip` no GitHub Releases.

---

## 2. Assistente Portátil de Linha de Comando (`gerenciar_especies.py` — Mantenedor)
Para mantenedores que desejam atualizar o trio no UniProt, adicionar novas espécies ou gerar uma nova Release:

### Pré-requisito (apenas para reconstruir / adicionar espécies)
```bash
conda install -c bioconda diamond
# Se o diamond estiver em outro ambiente conda fora do PATH:
export DIAMOND_BIN=/caminho/para/bin/diamond
```

### Configurações das espécies incluídas
- `configs/pb18.yaml` (*Paracoccidioides brasiliensis* Pb18)
- `configs/sb5110.yaml` (*Sporothrix brasiliensis* 5110)
- `configs/calbicans.yaml` (*Candida albicans* SC5314)

### Comandos principais
```bash
# 1. Verificar versões reais no UniProtKB (X-Total-Results + X-UniProt-Release)
.venv/bin/python scripts/gerenciar_especies.py verificar

# 2. Reconstruir um ou todos os bancos do trio baixando dados NOVOS do UniProt (--refresh)
#    Nota: --refresh limpa o cache antigo em work_species/ para garantir dados realmente atualizados.
#    No Pb18, se o arquivo eggNOG estiver disponível (ou passado via --eggnog), o Nível 3 é preservado;
#    caso contrário, o script emite um aviso explícito antes de construir.
.venv/bin/python scripts/gerenciar_especies.py reconstruir --species all --refresh

# Exemplo especificando o arquivo eggNOG explicitamente para o Pb18:
.venv/bin/python scripts/gerenciar_especies.py reconstruir --species pb18 --refresh \
  --eggnog /caminho/para/pb18_eggnog.emapper.annotations

# 3. Adicionar uma nova espécie por Proteome ID do UniProt (valida 'Reference proteome' automaticamente)
.venv/bin/python scripts/gerenciar_especies.py adicionar \
  --id Plutzii --proteome UP000002059 --preset onygenales --locus-prefix PAAG_

# 4. Adicionar um proteoma próprio do laboratório (FASTA proteico local)
.venv/bin/python scripts/gerenciar_especies.py adicionar \
  --id MinhaCepa --fasta /caminho/proteoma.fasta --preset sordariomycetes
```

Presets filogenéticos embutidos (todos validados como *Reference proteome* no UniProtKB):
- `onygenales`
- `sordariomycetes`
- `saccharomycetales_ctg`

> **Atenção biológica (Clado CTG):** para leveduras do clado CTG (ex.: *Candida albicans*, *C. auris*), utilize sempre o proteoma proteico já traduzido oficialmente pelo UniProt/CGD (onde `CUG` codifica Serina, tabela genética 12).

---

## 3. Empacotar e Publicar uma Nova Release no GitHub

```bash
# 1. Empacota data/*_dicionario_*.sqlite + *_manifesto.json em release_dist/*.zip
#    e atualiza os hashes SHA-256 em configs/release_sources.json (preservando "github_repo")
.venv/bin/python scripts/empacotar_release.py

# 2. Testar a restauração com validação SHA-256 em pasta limpa
.venv/bin/python scripts/baixar_bancos.py --local-zip release_dist/dicionario_ortologia_bancos_v1.0.0.zip
```

Em seguida:
1. Anexe o `.zip` em **Releases → Draft a new release** no GitHub (ex.: tag `v1.0.0`, `v1.1.0`...).
2. Na 1ª publicação, preencha **ambos** `"github_repo": "<SEU_USUARIO>/<SEU_REPO>"` **e** `"download_url"` em `configs/release_sources.json` e faça commit + `git push` (assim a `v1.0.0` valida todos os hashes pelo manifesto local e Releases futuras também validam pelo `digest` SHA-256 nativo da API do GitHub Releases).
3. Nas Releases futuras (`v1.1.0`, `v1.2.0`...), basta publicar a nova Release no GitHub com o `.zip` anexado: o botão **Verificar nova Release (GitHub)** na aba **Sobre & Atualizações** de todos os colegas detectará a novidade automaticamente e, após instalar, gravará `data/.installed_release.json` para limpar o aviso de atualização!

---

## 4. Como incluir eggNOG (Nível 3) com rigor
- Execute `emapper.py` sempre excluindo o táxon do gênero-alvo (`--excluded_taxa <taxid_genero>`) para impedir anotação circular.
- **Nunca ative `import_go: true`** sem validação prévia de precisão com controle positivo.
- Aponte `annotations.eggnog.annotations_path` no YAML da espécie (ou passe `--eggnog` no `gerenciar_especies.py`) e reconstrua o `.sqlite`.

---

## 5. Checklist Obrigatório Antes de Publicar Nova Versão
- [ ] `data/*_dicionario_*.sqlite` com **0 experimentos** e **0 hits congelados em `deep_discovery`** (verificado por `pytest`).
- [ ] Nenhum arquivo de `projetos/`, `work_species/`, `release_dist/`, `.tools/`, `.venv/`, `configs/*_auto.yaml` ou `data/.installed_release.json` rastreado no Git (`git status` limpo).
- [ ] `INSTALAR_E_ABRIR.bat` e `DESINSTALAR.bat` com quebras de linha Windows **`CRLF`**; `abrir_dicionario.sh` e `desinstalar.sh` com **`LF`** (garantido por `.gitattributes`).
- [ ] Todos os testes passam no workspace (`.venv/bin/pytest -v`), no servidor ao vivo (`.venv/bin/python tests/smoke_test_server.py`), num `git clone` isolado **sem bancos** (0 falhas) e após restaurar o `.zip`.
- [ ] `node --check src/dicionario_ortologia/app/static/app.js` retorna 0 erros.
- [ ] `"github_repo"` e SHA-256 em `configs/release_sources.json` sincronizados com o `.zip` anexado na Release.
