# Lições Aprendidas — Erros Cometidos (v0.1 → v1.0) e Como Prevenimos Regressão

Este registro documenta de forma transparente os erros reais encontrados durante o desenvolvimento e revisão do **Dicionário de Ortologia Fúngica**, por que aconteceram, como foram corrigidos e qual teste automatizado impede que voltem a ocorrer.

---

## 1. Misturar banco de referência e projetos do usuário no mesmo `.sqlite`
- **O que aconteceu (v0.1–v0.3):** `experiments`, `experiment_values` e o cache ao vivo `deep_discovery` eram gravados dentro de `data/<especie>_dicionario.sqlite`. Reconstruir ou atualizar o dicionário sobrescrevia o arquivo e apagava silenciosamente os projetos do usuário — além de misturar dados experimentais locais no banco distribuível.
- **Como corrigimos (v0.4+):** Separação física em `data/*_dicionario_v1.0.sqlite` (aberto estritamente em `mode=ro`, `journal_mode=DELETE`) e `projetos/projetos.sqlite` (RW, listado no `.gitignore`), conectados em consulta via `ATTACH DATABASE`.
- **Prevenção permanente:** `test_rebuild_preserves_user_projects_and_keeps_dict_readonly` comprova que projetos e descobertas InterPro-N sobrevivem à reconstrução e o SHA-256 do dicionário não muda.

---

## 2. Colocar palpite do Nível 3 (eggNOG) na frente de ortólogo do Nível 2 na busca
- **O que aconteceu (v0.1–v0.5):** Em `search_proteins`, a consulta à tabela `eggnog_putative` (**Nível 3**) acontecia *antes* de `ref_hits` (**Nível 2**). Ao buscar `RIM101` no Pb18, aparecia primeiro `PADG_11177` (proteína curta de 78 aa, *sem hit* nas 6 espécies de referência, marcada apenas pelo eggNOG), empurrando o ortólogo real `PacC/RIM101` (`PADG_00964`, 429 aa) para 2º lugar — violando a própria Escada de Confiança do aplicativo.
- **Como corrigimos (v1.0):** Ordenação estrita **Nível 1 (UniProt + aliases) → Nível 2 (`ref_hits` por classe `1:1` e `bitscore DESC`) → Nível 3 (`eggnog_putative` por `score DESC`) → FTS5**.
- **Prevenção permanente:** `test_search_respects_confidence_ladder_rim101` exige `C1FYT8` (`PADG_00964`) em 1º lugar para `RIM101` no Pb18.

---

## 3. Vazamento sutil de dados internos em tabelas auxiliares e scripts locais
- **O que aconteceu (v0.4–v0.5):** Mesmo depois de remover experimentos do banco principal, dois vestígios de análises internas não publicadas ainda restavam: (a) 12 proteínas pré-congeladas em `deep_discovery` no banco do Pb18; e (b) um script local de carga no histórico do Git.
- **Como corrigimos (v1.0):** `frozen_interpro_dir` zerado no manifesto público (`deep_discovery` vazia na distribuição; InterPro-N ao vivo funciona sob demanda em `projetos.sqlite`), script local removido e histórico Git limpo antes da publicação.
- **Prevenção permanente:** `test_pb18_dictionary_is_clean_and_has_no_unpublished_experiments` verifica tanto ausência de tabelas de experimento quanto `COUNT(*) == 0` em `deep_discovery` nos bancos distribuíveis.

---

## 4. Cair na própria armadilha dos homônimos na anotação em lote
- **O que aconteceu (v0.1–v0.3):** `annotate_batch_ids` devolvia apenas `by_ref[key][0]`. No Pb18, consultar `ATRR` retornava só a redutase `C1G5X0` (*A. nidulans* `ATRR`) e omitia silenciosamente o fator de transcrição `C1GBE9` (*A. fumigatus*/*A. nidulans* `atrR`), também `1:1`.
- **Como corrigimos (v0.4+):** Quando um gene de referência aponta para ≥ 2 proteínas distintas, o lote devolve **todas** as candidatas com `modo_match = "via_referencia_homonimo"`, espécie de referência, classe e alerta explícito na UI e no Excel.
- **Prevenção permanente:** `test_batch_homonym_atrr_returns_both_candidates` exige ambas (`C1G5X0` e `C1GBE9`) com alerta.

---

## 5. Ignorar sinônimos UniProt e convenções de nomenclatura de *Candida*
- **O que aconteceu (v0.3):** O builder indexava apenas o primeiro `GN=` do FASTA, descartando `Gene Names` completos (`CAALFM_C500660CA`, `CaO19.922`, `SPBR_00181`). IDs clássicos de *C. albicans* (`orf19.922`, `CaO19.922`, `CAALFM_C500660CA`) falhavam.
- **Como corrigimos (v0.4+):** `parse_uniprot_gene_aliases` indexa todos os sinônimos em `protein_aliases` + `search_fts` e gera equivalência automática `CaO19.* <-> orf19.*`.
- **Prevenção permanente:** `test_candida_and_sporothrix_aliases_resolution`.

---

## 6. Aceitar erros silenciosos na importação de tabelas e no lote
- **O que aconteceu (v0.2–v0.4):** Oito falhas silenciosas foram detectadas em duas rodadas de auditoria:
  1. Dois *protein groups* na mesma proteína contados em dobro e sobrescritos sem aviso;
  2. Reenvio de camada misturando linhas antigas e novas;
  3. Espécie errada criando experimento vazio;
  4. `-Log p-value` nominal do Perseus sugerido como significância sem aviso de não-ajuste;
  5. CSV brasileiro (`;` + vírgula decimal) não lido em arquivos `.csv`;
  6. Reimportação do mesmo arquivo gerando colisão de `exp_id` e sobrescrevendo o contraste anterior sem aviso;
  7. Coluna de `logFC`/`adjP` preenchida com texto aceita com HTTP 200 e 100% de `NULL`;
  8. Termos fora do match exato no lote (ex.: `CYP51` no Pb18) retornando `"nao_encontrado"` sem sugerir candidatos da busca textual.
- **Como corrigimos (v0.4–v0.5):** Validações rígidas (HTTP 400 para espécie errada ou coluna numérica com texto; `DELETE` antes de substituir camada; sufixo `_2` para evitar colisão de contraste; deduplicação determinística reportada; detecção de `;` em CSV; aviso de p-valor nominal; sugestão FTS5 com botão para Explorar no lote).
- **Prevenção permanente:** Testes dedicados em `tests/test_builder_and_api.py` para cada um dos 8 cenários.

---

## 7. Imprecisões científicas de rotulagem e descrição
- **O que aconteceu (v0.1–v0.3):** Nível 1 chamava-se *"Referência Curada"* mesmo com apenas 53/8.398 proteínas `reviewed` no Pb18 e 0/9.091 em *S. brasiliensis*; e a `ATRR` de *A. nidulans* estava descrita incorretamente como α-aminoadipato redutase quando o próprio banco UniProt a descreve como **glicina betaína redutase** (`A0A1U8QWA2`).
- **Como corrigimos (v0.4+):** Nível 1 renomeado para **Anotação UniProt** exibindo contagens reais `reviewed/unreviewed`; descrição de `ATRR` corrigida contra o banco.
- **Regra para o futuro:** Nunca citar função de proteína de memória na documentação — conferir sempre no banco real.

---

## 8. APIs externas, contratos UI ↔ API, CLI silenciosa e barreiras de instalação
- **O que aconteceu (v0.1–v0.5):** URL web do InterPro exigia `reviewed`/`unreviewed`; keep-alive no InterPro-N falhava após HTTP 204; `UP000033710` era *Non Reference proteome* (stream vazio → trocado por `UP000018087`); `app.js` tinha rota `/api/batch/upload_annotate` e nomes de campos divergentes no scatter; a CLI escolhia `sb5110` silenciosamente por ordem alfabética; e instalar ou atualizar bancos ainda exigia comandos no terminal.
- **Como corrigimos (v0.4–v1.0):** Contratos alinhados, cabeçalhos anti-cache, CLI imprimindo sempre `[Banco | Espécie]`, atualização/download/upload `.zip` de bancos 100% na interface web e instalador duplo-clique autônomo (`INSTALAR_E_ABRIR.bat` com `uv.exe` + Python 3.12 portátil zero-PATH).

---

## 9. Instalador Windows (`CRLF` + UNC), falso alarme do UniProt, rebuild destrutivo e testes sem bancos (v1.0 final)
- **O que aconteceu (primeira tentativa de entrega da v1.0):**
  1. **Instalador `.bat` falhando no Windows:** gravado com quebras de linha Linux (`LF`), fazendo o `cmd.exe` engolir pedaços de comandos (como a porta), e sem guarda para caminhos UNC (`\\wsl.localhost\...`), onde o `cmd.exe` cai silenciosamente em `C:\Windows` e falha com *"Acesso negado"*.
  2. **Falso alarme permanente na *Candida albicans*:** o endpoint `/proteomes/UP000000559` somava contagens brutas do ENA (`6.030`), enquanto o UniProtKB real entrega `6.028` proteínas — fazendo a interface acusar "Atualização disponível" eternamente.
  3. **Botão "Reconstruir com DIAMOND" na UI podia piorar o Pb18 ou não atualizar nada:** ao rodar na interface sem eggNOG, as 7.509 anotações do Nível 3 sumiam sem aviso; e sem limpar `work_species/`, o script reaproveitava FASTAs antigos gravando a data de hoje.
  4. **Testes quebravam em clone recém-baixado:** sem os arquivos `.sqlite` (que ficam fora do Git), `15` dos `18` testes falhavam para quem clonava o repositório.
- **Como corrigimos (v1.0.0 final):**
  1. `INSTALAR_E_ABRIR.bat` convertido para **`CRLF`** estrito, protegido por `.gitattributes` (`*.bat text eol=crlf`, `*.sh text eol=lf`), com guarda explícita no topo bloqueando caminhos `\\...` com instrução clara; `abrir_dicionario.bat` redundante removido.
  2. `uniprot_service.py` consulta `/uniprotkb/search?query=proteome:{upid}&size=1` e lê os cabeçalhos reais **`X-Total-Results`** e **`X-UniProt-Release`** (`6.028` em *C. albicans* — zero falso alarme).
  3. Botão/rotas de rebuild DIAMOND removidos da UI (aba renomeada para **Sobre & Atualizações**); usuários atualizam com 1 clique via **GitHub Releases (`GET /api/releases/latest`)** ou `.zip` local (removendo `.sqlite` antigos da mesma espécie automaticamente); mantenedor reconstrói via `scripts/gerenciar_especies.py --refresh` com preservação/aviso do eggNOG do Pb18.
  4. `@pytest.mark.skipif` aplicado aos testes dependentes de banco: `pytest -v` agora retorna **0 falhas** tanto logo após `git clone` (sem bancos) quanto após restaurar o `.zip`.
- **Prevenção permanente:** `test_uniprotkb_header_parser_avoids_candida_false_alarm`, `test_github_release_latest_parser_and_api_endpoint`, asserção de `404` em `POST /api/databases/rebuild`, `tests/smoke_test_server.py` validando `atualizado` nas 3 espécies e teste automatizado de `git clone` limpo sem bancos.

---

## 10. Rastreamento de versão instalada, SHA-256 em Releases futuras, isolamento do `uv` e arquivos `*_auto.yaml`
- **O que a revisão final detectou:**
  1. Ao atualizar para uma Release futura (`v1.1.0`), `check_latest_github_release` comparava contra `configs/release_sources.json` (ainda em `1.0.0`) e mantinha o aviso de atualização mesmo após o banco já ter sido trocado.
  2. Quando apenas `github_repo` era usado (sem `download_url` fixo), o download não validava SHA-256, mas a interface ainda dizia *"verificados por SHA-256"*.
  3. Reconstruir *C. albicans* ou *S. brasiliensis* criava `configs/*_auto.yaml` com caminhos locais que não estavam no `.gitignore`; e o `uv.exe` no Windows salvava cache fora de `.tools\` se `UV_PYTHON_INSTALL_DIR`/`UV_CACHE_DIR` não fossem definidos.
- **Como corrigimos:**
  1. A versão efetivamente instalada passou a ser registrada em `data/.installed_release.json` (ignorado no `.gitignore`) e lida prioritariamente por `check_latest_github_release`.
  2. `parse_github_release_payload` passou a extrair o campo nativo `digest` (`sha256:...`) da API do GitHub Releases; quando nenhum hash de referência existe, a API retorna `sha256_verified: false` e a UI informa com transparência.
  3. `configs/*_auto.yaml` e `data/.installed_release.json` adicionados ao `.gitignore`; `UV_PYTHON_INSTALL_DIR` e `UV_CACHE_DIR` confinados em `.tools\` no `INSTALAR_E_ABRIR.bat`; desinstaladores portáteis seguros (`DESINSTALAR.bat` e `desinstalar.sh`) adicionados com preservação opcional de `projetos/` e `saidas/`.
- **Prevenção permanente:** `test_release_version_tracking_clears_update_banner_after_upgrade`, `test_github_release_digest_sha256_validation_and_honest_flag`, `test_desinstalar_sh_preserves_projects_and_saidas` e `test_delete_all_experiments_for_species`.
