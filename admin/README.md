# KW Promos · Administração privada M.1 e M.2.3

O painel consulta a última rodada Shopee e o catálogo de descoberta. O acesso é exclusivo de Kayan e Wallace. A navegação segue a separação de módulos do [benchmark](../docs/BENCHMARK_REPOSITORIES.md), sem importar código do Pega Oferta. Abrir o painel não dispara coleta comercial, revalidação, alteração de fila ou mensagens.

## Preparação em uma máquina privada

Execute na raiz do repositório em PowerShell. Ambiente validado com Python 3.12 e Node 24. Use o ambiente separado para manter as dependências fora do motor. O Node compila a interface e não precisa ficar em execução.

```powershell
python -m venv admin/.venv
admin\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r admin/requirements.txt
Push-Location admin/web
npm.cmd ci --ignore-scripts
$env:NEXT_TELEMETRY_DISABLED = "1"
npm.cmd run build
Pop-Location
```

O build só precisa ser repetido após alterações na interface ou nas dependências. Não sirva a pasta de exportação, não use o servidor de desenvolvimento do Next.js e nunca inclua admin na publicação da landing.

## Primeiro acesso

Antes de provisionar, restrinja as permissões do diretório de trabalho e de `admin/.private` à conta local responsável. No Windows use ACL NTFS e disco criptografado. Mantenha o relógio sincronizado. Cada sócio deve executar apenas seu comando uma vez, em terminal interativo privado, sem gravação ou compartilhamento de tela.

```powershell
admin\.venv\Scripts\python.exe -m admin provision kayan
admin\.venv\Scripts\python.exe -m admin provision wallace
```

Escolha uma senha exclusiva de 10 a 128 caracteres, leia o QR com seu autenticador e confirme o código atual. O QR é secreto. Feche o terminal e aguarde o próximo código. Um único administrador provisionado já pode entrar.

No PowerShell ou no VS Code (Terminal → Novo Terminal), execute o comando diretamente, sem redirecionamento, depurador ou painel de saída. A senha, a confirmação e o código ficam invisíveis, inclusive sem asteriscos. Pressione Enter uma vez por campo. A confirmação aparece após uma senha válida. Entradas vazias, fora do tamanho ou divergentes permitem nova tentativa no mesmo comando.

Depois de três tentativas inválidas de senha ou de MFA, repita o comando. Se não confirmou o MFA, descarte somente a entrada associada ao QR daquela tentativa. A criação das tabelas administrativas não significa que exista uma conta. A gravação da conta ocorre após a confirmação do MFA. Se já estiver provisionada, o comando informa isso antes de solicitar senha e preserva o acesso existente.

```powershell
admin\.venv\Scripts\python.exe -m admin serve
```

Abra [o login local](https://127.0.0.1:8443/login). Use o nome provisionado, senha e código de seis dígitos. O certificado local autoassinado dura 90 dias. Confira a impressão SHA-256 no visualizador de certificados do navegador com a exibida no terminal antes de prosseguir. Não desative a verificação TLS. Em caso de divergência, interrompa. Para renovar, pare com Ctrl+C, arquive o par local.crt e local.key em local protegido fora da pasta e reinicie. Confira novamente a impressão.

## Acesso e recuperação

```powershell
admin\.venv\Scripts\python.exe -m admin revoke kayan
admin\.venv\Scripts\python.exe -m admin disable wallace
```

Substitua pelo usuário afetado. O primeiro comando encerra sessões. O segundo também exclui o acesso daquele operador e exige novo provisionamento. Use-o se o autenticador ou a senha forem comprometidos. Não há recuperação pública.

- Senhas usam Argon2id. TOTP tem uso único por intervalo de 30 segundos. Há uma sessão por usuário, inatividade máxima de 30 minutos e duração máxima de 8 horas.
- Após 5 falhas por conta, 12 por endereço ou 30 globais em dez minutos, novas tentativas são limitadas. Sessões são verificadas no servidor. A auditoria local mantém até 50 mil eventos de acesso e administração, sem registrar as consultas de busca ou credenciais.
- O SQLite administrativo versão 1 em `admin/.private` contém segredos TOTP necessários à verificação, hashes e auditoria. Proteja também a chave TLS e backups. O acesso de escrita ao sistema operacional permite administrar contas. Não sincronize a pasta nem compartilhe capturas com terceiros.
- Apenas loopback. Antes de acesso remoto, validar rede privada, HTTPS confiável, origem exata, política de proxy, isolamento do serviço, ACLs, restauração e auditoria externa. Não encaminhe a porta para a internet.

## Descoberta por marketplace

Reinicie o servidor local após o build. Abra **Descoberta** no menu lateral ou acesse [o catálogo](https://127.0.0.1:8443/descoberta). A busca e os filtros consultam a base local. Miniaturas visíveis podem solicitar imagens públicas da Shopee pelo servidor mesmo sem APIs habilitadas. Preços, vendas e notas refletem a fonte. Um travessão indica informação ausente. A projeção comercial exibe como revisão todo candidato com procedência insuficiente. O estado bruto permanece disponível para auditoria. Abra um cartão ou linha para consultar motivos, pontuações, versões e correspondências.

A descoberta automática é exclusiva da API Shopee. Falhas não acionam CSV. GraphQL 10000 indica consulta sem sucesso, sem diagnóstico de causa. Confira o horário antes de usar resultados antigos. Um resultado parcial indica perda de página ou registro. Uma consulta concluída com zero registros pode refletir ausência de correspondências. O período de afiliação não confirma uma promoção ou cupom do aplicativo.

Recentes da API abre a última seleção disponível, ordenada por consulta. Campanhas e lojas guardam os dados da rede de afiliados, sem presumir vínculo com produtos. Populares inclui todas as rotas de produtos da API nas últimas 24 horas, inclusive recomendações e consultas individuais, com os mesmos vetos comerciais. Ordena por vendas decrescentes, com ausentes no fim. O período de vendas é desconhecido. O filtro de marca usa evidência explícita. O de tipo de loja usa o código da API. Abra Ver detalhes para conferir faixa, loja, evidências, versões e sugestões. A consulta por item ignora o cache. Um erro não confirma os valores anteriores. Os horários seguem o fuso do navegador.

O catálogo local usa v4. Para outra instalação v2, com o servidor parado, execute `admin\.venv\Scripts\python.exe -m admin.migrate_api_only` para ensaiar em cópia antes de considerar `--apply`. O utilitário cria o backup pré-migração ao lado do banco. Os dois backups históricos abaixo estão em `../kw-backups/`. Ensaio de 17/12/2026 em cópias temporárias, com SHA-256 idêntico ao original e `PRAGMA integrity_check` igual a `ok`.

| Backup | Versão | Fichas / revisões | SHA-256 |
|---|---:|---:|---|
| discovery-20261217-133755.sqlite | 4 | 104 / 256 | `0ccb6c72536c0886cb6596b506af5c90d82cef4edeb2d1e2cefe5f1c4c7d6d3c` |
| restore-m221.sqlite (16/12/2026) | 2 | 109571 / 109584 | `284e35df7bb38844ee56629f39cca6cf3ba8e6a314b0995e98b98f37bb8b1007` |

Para restaurar, pare os processos, preserve o conjunto atual incluindo WAL/SHM em separado e copie o backup v4 como discovery.sqlite em diretório privado limpo. Confira hash, versão e contagens antes de reabrir. O piloto utiliza um arquivo privado adicional, pilot.sqlite. Inclua-o nas próximas cópias consistentes para conservar aprovações, reservas e resultados.

```powershell
admin\.venv\Scripts\python.exe -m admin serve --sources
admin\.venv\Scripts\python.exe -m admin serve --sources --auto
```

Os dois comandos são alternativas ao servidor local padrão. Use apenas um servidor. Com `--sources`, a Shopee requer SHOPEE_API_ENABLED=true, App ID, segredo e endpoint oficial da configuração existente. A opção **Consultar fontes** permite busca por termo, 14 categorias documentadas no laboratório, melhor desempenho e recomendações. As categorias de consulta da fonte diferem das 36 classes comerciais do Global. Selecione uma a três páginas de até 20 anúncios. O Mercado Livre exige ML_ACCESS_TOKEN válido e permite uma página de pesquisa por termo. A autorização real depende do marketplace. Os registros ML ficam em revisão. Amazon e KaBuM estão indisponíveis.

Com `--auto`, o intervalo de descoberta é independente de qualquer publicação. Configure `SHOPEE_API_DISCOVERY_SECONDS` (1 a 86400, padrão 30) e `SHOPEE_API_HOURLY_BUDGET` (1 a 8000, padrão 300). Valores existentes continuam valendo. A rede respeita também `SHOPEE_API_RATE_LIMIT` e os bloqueios remotos. Para testar sem alterar arquivos, defina `$env:SHOPEE_API_DISCOVERY_SECONDS='30'` e `$env:SHOPEE_API_HOURLY_BUDGET='300'` no PowerShell antes de iniciar o servidor. Confirme o limite efetivo no painel.

A ordem base em 12 turnos reserva oito termos ordenados por vendas, duas buscas TOP_PERFORMING e duas rotas complementares. A estratégia adaptativa pula rotas em pausa ou com cache, favorece modalidades saudáveis e preserva uma vez a cada quatro despachos para a ordem base entre as rotas disponíveis. Uma modalidade que saiu da pausa volta sem retry na primeira tentativa. As 36 classes alternam termos gerais e específicos, sem promover palavras da busca a fabricante ou modelo. O ciclo completo de termos tem 108 consultas. Cada rota lê até três páginas e encerra se não houver novos IDs. O estado da rotação persiste. Não há publicação.

Em Descoberta, abra **Saúde da API** junto a Consultar fontes. A janela atualiza dados locais a cada cinco segundos. A contagem regressiva usa o relógio do servidor. A automação roda no processo iniciado com `--sources --auto`, inclusive sem navegador. O próximo horário indica uma tentativa de agendamento sujeita ao orçamento, ocupação e pausas. Reiniciar o processo reinicia o temporizador. Não abra um segundo servidor.

Cada rotação contabiliza 108 termos distintos. Uma resposta automática completa, mesmo vazia, marca o termo. Falhas, cache, respostas parciais e consultas manuais não avançam a cobertura. Termos pendentes voltam quando o cursor retorna. O progresso e a série de tamanho interno (inclui auditoria) começam com a nova instrumentação, sem reconstrução pelo cursor antigo. A série guarda até 24 pontos visíveis em 24 h. Métricas comerciais somam eventos, não produtos únicos. A taxa técnica considera até 5.000 tentativas nas últimas 24 h, incluindo retries. A reserva de requisições usa a janela móvel de uma hora. Termos livres e dados de autenticação não aparecem na telemetria.

Para uma validação real isolada, com o servidor parado e a API habilitada, `admin\.venv\Scripts\python.exe -m admin.validate_discovery --real --adaptive 390` usa o catálogo local e executa a mesma estratégia por até 390 segundos. Aceita 1 a 900 segundos. Consome orçamento real e atualiza o catálogo, sem publicar. Para em 60 tentativas, limite remoto, erro de autenticação, três buscas consecutivas com erro ou ausência de rota disponível. Resultados de lojas e campanhas não contam como produtos.

Em Descoberta, verifique a saúde e a última consulta. Populares ordena os anúncios por vendas decrescentes localmente. Ausentes ficam no fim. Novos e atualizados medem gravações, inclusive para auditoria. Fora da seleção inclui rejeitados e descartes de escopo, portanto as contagens não são aditivas. IDs repetidos são observados dentro da busca. Alertas de possível duplicação entre IDs distintos permanecem nas fichas da lista. Acesse Auditoria de rejeitados para inspecionar vetos. A consulta individual atualiza o anúncio sem confirmar preço no checkout.

Após duas falhas consecutivas por modalidade, pausa inicial de cinco minutos com jitter de até 20 segundos. Reincidências dobram a pausa até uma hora. A primeira tentativa após a pausa é exclusiva, sem retry. Falhas transitórias admitem backoff com jitter, limitado pela configuração, no máximo dois retries e sujeito à pausa. Erros de autenticação e permissão não recebem retries. O painel conserva o catálogo mesmo quando a busca falha.

Há uma trava por catálogo durante toda a consulta. Os 30 inícios por hora e intervalo mínimo de três segundos protegem a entrada manual. A reserva de rede é compartilhada por consultas manuais e automáticas, incluindo cada página e retry. Cache por consulta de 15 minutos, exceto revalidação individual. Consultas automáticas com o mesmo conjunto de IDs, mesmo em outra ordem, aguardam 30, 60 e até 120 minutos. Um conjunto diferente restaura a cadência base. Melhor desempenho e recomendações podem continuar em páginas inéditas durante uma hora, quando hasNextPage indicar continuação. Se uma continuação repete uma página ou conjunto de IDs já visto na mesma sequência, o painel encerra a paginação e espaça a próxima tentativa. O histórico de controle usa as últimas 2.000 consultas de até 24 h. O laboratório antigo mantém seu próprio teto de 100 por execução. Um limite remoto pausa as consultas Shopee por uma hora. Mercado Livre permite até 20 consultas por hora. As imagens têm orçamento separado de 480 pedidos por hora e cache de 32 imagens. O histórico do catálogo ainda exige política de retenção antes de operação contínua em escala.

## Cobertura comercial M.3.2

Em Descoberta → Saúde da API, consulte a última pesquisa de produtos com diagnóstico nas últimas 24 horas. Cada ID conta uma vez por indicador naquela consulta. Identificados são anúncios processados pelo avaliador, sem garantia de modelo canônico. Relevantes passaram pelo recorte sem veto. Rejeição de qualidade registra o veto por nota abaixo do piso. Pendências podem coexistir. Confira modalidade, horário, combinações e categoria antes de interpretar perdas. Sem consulta compatível aparece o estado vazio. Abrir o diagnóstico não dispara coleta.

O registro privado de procedência em `feeds/procedencia/registro.json` aceita campos opcionais de texto por anúncio. Preencher somente após verificar a prova correspondente no documento vinculado por SHA-256. O hash protege a integridade, sem validar o teor. Omitir campos desconhecidos.

- `condition` aceita `new`, `used` ou `refurbished`.
- `price_basis` aceita `sem_variantes`, `variante_unica`, `acessorio`, `cupom` ou `pagamento`. Somente `variante_unica` exige e aceita `model_id` numérico positivo em texto e `model_name`. As duas primeiras bases exigem prova de preço ordinário inequivocamente associado, sem condicionantes. Não usar se houver várias opções ou dúvida sobre a opção exibida.
- Sem prova vigente e compatível a ficha permanece sem esse complemento. O Radar não escreve nesse registro. Para validar sem fontes reais, execute `admin\.venv\Scripts\python.exe -B -X utf8 -m unittest tests.test_demand admin.test_coverage`.

## Dados da visão geral e validação

O servidor procura a pasta mais recente `feeds/curadoria_AAAAMMDD_HHMMSS` com marcador `monitoramento.json`. Lê contagens de `resumo.json`, listas CSV de elegíveis, monitoramento e rejeitados (prioriza a subpasta `listas`) e, quando disponível, a projeção `candidatos.jsonl`. Nem toda decisão tem ficha exportada. Busca por nome ou ID, filtros e paginação se aplicam às fichas. O painel mostra preços e decisões da rodada, inclusive limitações de rodadas antigas. Sem recálculo ou garantia de validade atual.

Com a pasta ausente, a tela informa ausência de rodada. Se a leitura falhar, confira permissões, integridade e limites de 512 KiB para o resumo, 16 MiB por CSV, 24 MiB para JSONL e 35 mil fichas. Não substitua os relatórios por arquivos não confiáveis.

```powershell
admin\.venv\Scripts\python.exe -B -X utf8 -m unittest admin.test_admin admin.test_discovery admin.test_resilience
admin\.venv\Scripts\python.exe -B -X utf8 -m admin.check_browser
```

O segundo comando é opcional. Requer Edge instalado, build, uma rodada com anúncios e catálogo importado com pelo menos duas páginas de candidatos. Usa porta local, conta, perfil e certificado temporários. Bloqueia downloads de imagens por padrão. A opção explícita `--demo-images` permite quatro pedidos reais. As capturas locais em `admin/.screenshots` contêm informações comerciais reais e ficam fora do Git.

## Radar de Ofertas

Na raiz, execute `npm.cmd --prefix admin/web run build` e inicie `admin\.venv\Scripts\python.exe -m admin serve` sem flags de fontes ou automação. Entre com MFA e abra [Radar de Ofertas](https://127.0.0.1:8443/radar). Não execute duas instâncias na mesma porta.

1. Selecione **Nova oportunidade**. Marketplace e título bastam. A categoria é opcional e usa as 36 classes atuais. Informe preços em reais sem separador de milhar, data no horário local e quantidades inteiras. Deixe desconhecidos em branco.
2. Use o ID do anúncio, ASIN para Amazon ou código do produto para KaBuM. Cole links previamente emitidos. Imagens aceitam somente referências HTTPS de domínios compatíveis, sem consulta na URL e com autorização declarada. Não há download ou prévia remota. Insira somente texto nas observações e descreva a evidência da loja. Não inclua credenciais.
3. Salve para revisão. Abra a linha para conferir a versão salva, informações pendentes e editar. Um conflito de versão exige reabrir a ficha atualizada. O marketplace é fixo após a criação. Mesmo ID ou link no marketplace bloqueia novo cadastro. Títulos iguais geram aviso. Um ID que aparecer depois na descoberta será sinalizado.
4. Atribuição, condição comercial, validade e preço final continuam pendentes de comprovação. O Radar não autentica provedores, não monitora grupos e não publica.

**Reserva supervisionada simulada.** Complete a ficha da oferta real, incluindo a URL original do anúncio, o link de afiliado previamente conferido, a variante, o vendedor, a condição nova, a disponibilidade e a evidência documental de preço, qualidade e procedência. Registre o preço normal e, separadamente, Pix ou preço com cupom, resgate, elegibilidade e condições. O piloto aceita Shopee, Mercado Livre e Amazon. Pagamentos complexos ficam para revisão.

Salve e abra a versão desejada. Escolha **Simulado local**, prepare a prévia e confirme a aprovação. Em até dez minutos, confira novamente a página oficial por meio autorizado, redigite preço normal e variante, registre a evidência sem dados pessoais e confirme estoque e condições antes de reservar. Divergência exige nova aprovação. A cópia da mensagem é registrada separadamente após a operação da área de transferência. Falha e resultado incerto encerram as tentativas simuladas daquele anúncio. A publicação em destino real requer autorização e confirmação independentes.

Teste isolado no Edge com `admin\.venv\Scripts\python.exe -B -m admin.check_browser --radar` após o build. O modo Radar usa conta, catálogo e pasta de relatórios temporários.

## OAuth privado do Mercado Livre

M.2.4.1 foi validado somente com mocks. As instruções abaixo ficam reservadas para uma rodada autorizada. Antes, confirme no DevCenter a finalidade admitida para a aplicação brasileira, a conta administradora titular, as permissões funcionais de leitura e a aceitação da URI HTTPS literal abaixo, incluindo IP, porta e caminho. Ative Authorization Code e PKCE S256. Habilite `offline_access` apenas se autorizado a renovar. Não solicite escrita. Se o portal recusar loopback ou exigir outro domínio, pare para revisar a arquitetura. Não publique o Admin.

Na configuração privada do servidor, defina `ML_ADMIN_CLIENT_ID` com o App ID numérico e `ML_ADMIN_CLIENT_SECRET` com o segredo da aplicação. Use `ML_ADMIN_REDIRECT_URI=https://127.0.0.1:8443/oauth/mercadolivre/callback`. A chave `ML_ADMIN_TOKEN_KEY` deve ser Fernet independente. Exemplo para PowerShell no Windows, na raiz do projeto, em sessão privada sem transcrição. Execute o primeiro bloco **uma única vez** em instalação nova. O DPAPI vincula a chave ao usuário e máquina.

```powershell
$arquivo = Join-Path $env:LOCALAPPDATA 'kw-promos-ml.key'
if (Test-Path -LiteralPath $arquivo) { throw 'Chave já existente' }
$nova = admin\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
if ($LASTEXITCODE -ne 0) { throw 'Falha ao gerar chave' }
$nova | ConvertTo-SecureString -AsPlainText -Force | ConvertFrom-SecureString | Out-File -FilePath $arquivo -NoClobber
Remove-Variable nova
```

A cada inicialização dedicada à validação, sem outro processo na porta 8443, execute o bloco abaixo. Não inicie outras aplicações nessa sessão. Ao encerrar, feche o terminal.

```powershell
$arquivo = Join-Path $env:LOCALAPPDATA 'kw-promos-ml.key'
$chave = Get-Content -LiteralPath $arquivo | ConvertTo-SecureString
$env:ML_ADMIN_TOKEN_KEY = [System.Net.NetworkCredential]::new('', $chave).Password
admin\.venv\Scripts\python.exe -m admin serve --sources
```

1. Confira o certificado local pelo procedimento M.1. Entre em `https://127.0.0.1:8443/login` com MFA. Abra `https://127.0.0.1:8443/oauth/mercadolivre` no mesmo navegador. Confira `configuration=configured`.
2. Clique em **Autorizar via Mercado Livre**. Confira o domínio oficial, a conta e o consentimento. Conclua em até cinco minutos, sem compartilhar a URL de retorno. Não use “Consultar fontes” para testar a nova concessão.
3. Confira `authentication=valid`, `last_oauth_success` e `scopes` em `/api/ml/status`. A validade é local. `api_health=unverified` e `discovery=disabled` referem-se à nova integração. Não há consulta de rede nessa leitura. O caminho manual antigo continua independente via `ML_ACCESS_TOKEN`.
4. Em `expired` a renovação autorizada será sob demanda pelo backend, quando existir operação habilitada. Em `reauthorize`, confira o erro, interrompa tentativas e obtenha nova autorização. Para remover acesso, use **Revogar acesso local** e revogue também no provedor. Se perder a chave, revogue no provedor antes de recuperar o cofre.

Consulte a [matriz e limites da rodada seguinte](../docs/MERCADO_LIVRE.md). Regressão local com `admin\.venv\Scripts\python.exe -B -m unittest admin.test_ml_oauth`.
