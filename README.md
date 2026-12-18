# VAP Vistoria — Sistema de Gestão

Sistema web em Django para a VAP Vistoria (vistoria cautelar, regravação, capacitação, limpeza e pequenos reparos).

**Etapa atual: 6 — Interface** (identidade visual sobre as etapas 1 a 5; nenhuma regra de negócio mudou).

## Como rodar (Windows / PowerShell)

```powershell
# 1. Criar e ativar o ambiente virtual
py -m venv venv
.\venv\Scripts\Activate.ps1

# 2. Instalar dependências
pip install -r requirements.txt

# 3. Configurar variáveis de ambiente
copy .env.example .env      # depois edite o .env e troque a SECRET_KEY

# 4. Criar o banco (isto também cria os grupos Administrador e Funcionário)
python manage.py migrate

# 5. Popular com dados FICTÍCIOS e criar usuários de teste
python manage.py popular_dados

# 6. Iniciar o servidor
python manage.py runserver
```

Acesse http://127.0.0.1:8000/

Se o PowerShell bloquear o `Activate.ps1`, use `.\venv\Scripts\python` no lugar de `python`.

### Usuários de teste (criados por `popular_dados`)

| Usuário | Senha | Perfil |
|---|---|---|
| `admin_teste` | `Admin@12345` | Administrador |
| `funcionario_teste` | `Func@12345` | Funcionário |

Use estas senhas apenas em desenvolvimento. Para criar um administrador real: `python manage.py createsuperuser` e depois adicione o usuário ao grupo *Administrador* em `/admin/`.

### Testes

```powershell
python manage.py test
```

## Perfis e permissões

| | Clientes / Alunos / Veículos | Tipos de serviço | Atendimentos | Agenda | Dashboard | Financeiro |
|---|---|---|---|---|---|---|
| **Administrador** | consultar, criar, editar, excluir | consultar, criar, editar, excluir | tudo, incluindo valor/desconto, reabrir e excluir | tudo, incluindo excluir, reabrir cancelados e editar o horário de funcionamento | tudo, incluindo faturamento, ticket médio, a receber, top clientes e exportação CSV | tudo: recebimentos, estornos, despesas, contas a receber/pagar, fluxo de caixa, relatório mensal e fechamento de mês |
| **Funcionário** | consultar, criar, editar, excluir | somente consultar | consultar, criar, editar, mudar status e registrar recebimento (sem valor/desconto, reabrir ou excluir) | ver a agenda de todos, criar, editar, mudar status e remarcar (sem excluir nem reabrir) | só indicadores operacionais (quantidades, status, agenda, taxas); sem faturamento, valores, ranking por receita nem CSV | **nada**, exceto registrar um recebimento (com a data de hoje) na tela do atendimento; não edita, não estorna e não vê totais nem despesas |

Os grupos são criados automaticamente após `migrate` (`contas/apps.py`) ou manualmente com `python manage.py criar_grupos`. As regras ficam em um só lugar: `contas/permissoes.py`.

## Atendimentos (etapa 2)

Cada serviço prestado ou solicitado é um **atendimento** (`atendimentos/`): cliente, tipo de serviço, veículo (ou aluno, nas capacitações), valor, pagamento e status (Solicitado → Agendado → Em andamento → Concluído; Cancelado a qualquer momento antes de concluir).

- O valor cobrado é **copiado** do tipo de serviço na criação; alterar o valor padrão depois não muda atendimentos antigos.
- Toda mudança de status, pagamento e valor gera uma linha no **histórico** (quem, quando, de/para), exibido como linha do tempo. A gravação passa sempre por `atendimentos/historico.py`.
- Concluído/Cancelado só volta a "Em andamento" (reabertura) pelo Administrador; o Funcionário ainda pode registrar o pagamento.
- Permissões personalizadas: `atendimentos.alterar_valor` e `atendimentos.reabrir` (só Administrador).
- Para gerar de novo os atendimentos fictícios (apaga TODOS os atendimentos): `python manage.py popular_dados --refazer-atendimentos`.

## Agenda (etapa 3)

App `agenda/`: cada **agendamento** é um horário marcado para um atendimento (um atendimento pode ter vários: remarcações, aulas de um curso).

- **Telas** (menu *Agenda*): calendário (mês/semana/dia; no celular abre na lista do dia), lista com filtros, pendências, e o horário de funcionamento (só Administrador). A página inicial tem o bloco *Hoje*.
- **Calendário:** [FullCalendar 6](https://fullcalendar.io/) (licença MIT), servido localmente (`static/vendor/fullcalendar/`, versão 6.1.15). Foi escolhido por já trazer mês/semana/dia/lista, funcionar bem em tela de toque e dispensar build (Node). Os eventos vêm de `/agenda/eventos/` e levam só horário, serviço, cliente e status (sem telefone, CPF ou endereço). As cores dos status ficam em variáveis de `tokens.css`.
- **Regras** (`agenda/regras.py`): criar agendamento move o atendimento *Solicitado* para *Agendado*; *Iniciar* põe o atendimento em *Em andamento*; *Concluir* pergunta se o atendimento também deve ser concluído; *Remarcar* cria um novo agendamento ligado ao antigo (que vira *Remarcado*). Tudo vai para o histórico do atendimento.
- **Avisos (não bloqueiam):** conflito de horário (mesmo responsável ou o local fixo da empresa) e horário fora do expediente. O formulário lista os conflitos e só salva marcando *Salvar mesmo assim*.
- **Travas:** Cancelado, Não compareceu e Remarcado só o Administrador altera ou reabre (permissão `agenda.reabrir`).
- **Fuso:** `America/Sao_Paulo` em todo o projeto (`USE_TZ=True`).
- Dados fictícios da agenda: `python manage.py popular_dados` (só cria se não houver agendamentos). Para refazer: `python manage.py popular_dados --refazer-agenda`.

## Dashboard (etapa 4)

App `dashboard/` (sem modelos): tudo é calculado a partir dos atendimentos e agendamentos.

- **Onde ficam as regras:** `dashboard/services.py` concentra TODAS as definições (cabeçalho do arquivo) e só usa agregações do banco (`Count`, `Sum`, `TruncMonth`, `ExtractWeekDay`...). `periodos.py` calcula períodos e o comparativo; `graficos.py` monta os dados dos gráficos. Views e templates só exibem. O módulo financeiro (etapa 5) pode reutilizar `services.py`.
- **Definições:** serviço realizado = atendimento *Concluído* (pela data do atendimento); faturamento = soma de (valor cobrado − desconto) dos concluídos, sem cancelados; ticket médio = faturamento ÷ serviços; taxas de cancelamento, conclusão e não comparecimento, clientes novos/recorrentes: veja a caixa “Como os números são calculados” na própria tela.
- **Gráficos:** [Chart.js 4](https://www.chartjs.org/) (licença MIT) servido localmente (`static/vendor/chartjs/`, versão 4.4.3). Os dados vão em JSON na página, e `static/js/dashboard.js` desenha tudo; as cores vêm de variáveis CSS (`--cor-grafico-*`, `--cor-categoria-*`).
- **Componentes:** `templates/dashboard/componentes/` (indicador, variação, gráfico, “sem dados”, definições) para reutilizar no financeiro.
- **Privacidade e permissões:** a parte financeira só é calculada e enviada para quem tem `atendimentos.ver_faturamento`; o CSV exige `atendimentos.exportar_dados`. Ambas são só do Administrador. Para o Funcionário a chave `financeiro` nem existe no contexto da página.
- **CSV:** separador `;`, UTF-8 com BOM e vírgula decimal (abre direto no Excel em português); células de texto que começam com `=`, `+`, `-` ou `@` recebem um apóstrofo para não virarem fórmula.
- **Cache:** não usado (consultas agregadas rápidas); se ficar lento, um cache de ~5 min em `DashboardView` resolve.
- **Dados fictícios:** 12 meses com sazonalidade, ~320 atendimentos, clientes recorrentes e clientes que “chegam” no meio do ano. Para regenerar: `python manage.py popular_dados --refazer-atendimentos` (apaga todos os atendimentos e agendamentos e recria).

## Financeiro (etapa 5)

App `financeiro/` (somente Administrador). O dinheiro nasce dos atendimentos, sem digitar duas vezes.

- **Regimes:** *caixa* (resultado, entradas e saídas, fluxo): receita = recebimento na **data do recebimento**; despesa = pagamento na **data do pagamento**. *Competência* (só “a receber”, “a pagar” e lucro por serviço): o que foi vendido ou devido. Resultado = recebido − despesas pagas; margem = resultado ÷ recebido. Todas as definições estão no cabeçalho de `financeiro/services.py` e num texto de ajuda na tela. O faturamento do Dashboard de desempenho (serviço concluído) não mudou; a tela do Financeiro mostra a diferença entre os dois.
- **Recebimentos:** um atendimento pode ter vários (pagamento em partes). A **situação do pagamento é calculada** (Pendente, Parcial, Pago) a partir da soma dos recebimentos contra o valor devido; `valor_pago` e `situacao_pagamento` no atendimento são só uma cópia gravada por `financeiro.regras.recalcular_pagamento`. O total recebido não ultrapassa o devido. O Administrador **estorna** (fica registrado com motivo, nunca é apagado).
- **Despesas:** categorias editáveis (12 padrão), vencimento e pagamento, fornecedor, comprovante (PDF/JPG/PNG até 5 MB, fora de pastas públicas em `arquivos_privados/`, servido só por `/financeiro/despesas/<id>/comprovante/` a quem tem acesso) e vínculo opcional a um tipo de serviço (despesa direta). **Recorrentes:** marque “repetir todo mês”; as dos próximos 2 meses são geradas ao abrir o Financeiro ou por `python manage.py gerar_despesas_recorrentes`, sem duplicar (há também uma restrição única no banco).
- **Fechamento de mês:** mês fechado bloqueia criar, editar e estornar lançamentos com data nele (recebimento: a data do recebimento; despesa: o pagamento ou, se não paga, o vencimento). Reabrir fica registrado com usuário e data. Só meses já encerrados podem ser fechados.
- **Auditoria:** todo lançamento guarda quem criou e quem alterou por último; alterações de valor, estornos, pagamentos, exclusões e fechamentos entram em `RegistroAuditoria`; recebimentos também entram no histórico do atendimento.
- **Telas:** resumo (com gráficos), a receber (faixas de atraso), a pagar (faixas de vencimento), fluxo de caixa (+ projeção de 30 dias), recebimentos, despesas, categorias, resultado do mês (imprimível e CSV para Excel) e meses.
- **Valores:** sempre `Decimal`, arredondados em centavos (meio para cima) por `financeiro/dinheiro.py`, exibidos como R$ 1.234,56. Operações que mexem em mais de uma tabela usam `transaction.atomic`.
- **Dados fictícios:** `python manage.py popular_dados --refazer-atendimentos --refazer-financeiro` recria atendimentos com recebimentos (à vista, parcelados, parciais, pendentes e atrasados), 12 meses de despesas (fixas, variáveis, recorrentes, em aberto e vencidas) e 2 meses fechados.

### Relatórios em PDF (só o Administrador)
- **Cada aba do Financeiro** tem "Gerar PDF": escolha de blocos, colunas, orientação e "ocultar nomes" (só iniciais). Nas listas dá para marcar linhas ou pegar o filtro atual inteiro.
- **"Relatório do Financeiro"** (topo): um PDF com as abas marcadas, índice e período por mês, intervalo ou ano. A receber, Devedores, A pagar e Repasses mostram o que está em aberto hoje.
- Os números vêm das mesmas consultas das telas (`financeiro/filtros.py` e `services.py`); o desenho está em `financeiro/relatorios_pdf.py` e as seções em `financeiro/relatorios.py`.
- **Placa, marca e modelo** entram como colunas escolhíveis em Recebimentos, A receber, Devedores e Repasses (serviço sem veículo mostra "—").
- **Consultas, Vistoria Cautelar, Vip/Preparação e Regravações** têm "Gerar relatório" (só Administrador), com o mesmo mecanismo (`financeiro/relatorios_modulos.py`). Chassi e proprietário só saem se forem marcados na janela; CPF/CNPJ, telefone e endereço nunca.
- Limite de 3.000 linhas por relatório. O PDF não é guardado; a auditoria registra quem emitiu, qual relatório, período e quantidade de linhas, sem nomes nem valores.

## Interface (etapa 6)

- **Estilo único:** fundo em gradiente azul-petróleo/marinho com brilho aqua suave, cartões de vidro fosco, destaque em menta, títulos condensados e números grandes. Um tema só, mas tudo em variáveis (`tokens.css`), então um segundo tema é só repetir os valores.
- **Tudo local (LGPD e funciona sem internet):** fontes Inter e Barlow Condensed (licença SIL OFL 1.1), ícones Lucide (ISC), Chart.js e FullCalendar (MIT). As licenças estão em `static/vendor/fonts/` e `static/icons/`.
- **Convenção de classes:** BEM em português: `bloco`, `bloco__elemento`, `bloco--modificador` (ex.: `.indicador__titulo`, `.btn--secundario`); estados como `.ativo`. Sem `style="..."` nos templates.
- **Vidro com bom senso:** `backdrop-filter` só onde há suporte (senão, cor sólida semitransparente); tabelas e listas usam vidro opaco, sem blur.
- **Barra lateral:** só ícones; abre ao passar o mouse ou focar com o teclado. Abaixo de 900 px vira gaveta (botão no topo). Tabelas largas viram cartões no celular.
- **Impressão:** em `@media print` os tokens trocam para fundo branco e texto escuro, sem vidro nem gradiente, com a logo no topo.
- **Logo:** o arquivo recebido é pequeno (225 px, JPEG). A versão clara (`logo-vap-clara.png`, barra lateral e favicon) e a versão sobre fundo transparente (`logo-vap.png`, login, erros e impressão) foram geradas dele; para ficar nítida em tamanho grande, troque por um SVG ou PNG de alta resolução.
- Páginas `403`, `404` e `500` com a identidade da empresa e caminho de volta.

## Publicar na Vercel

O projeto já tem `vercel.json` (roda `build.py`: migra o banco e, se pedido, carrega dados de exemplo) e a Vercel detecta o Django pelo `manage.py`. O que a Vercel **não** oferece é disco: o SQLite não funciona lá, então é preciso um Postgres externo.

1. **Banco:** no painel da Vercel, aba *Storage*, crie um Postgres (Neon) e conecte ao projeto; isso define `DATABASE_URL` sozinho. (Ou use qualquer Postgres e defina `DATABASE_URL` à mão.)
2. **Variáveis** (Settings > Environment Variables): `SECRET_KEY` (uma chave longa e aleatória; gere com `python -c "import secrets; print(secrets.token_urlsafe(50))"`) e `DEBUG=False`. Para domínio próprio, também `ALLOWED_HOSTS` e `CSRF_TRUSTED_ORIGINS`.
3. **Deploy:** *Redeploy*. O build aplica as migrações no Postgres.
4. **Dados e usuários de teste (no próprio deploy):** em Environment Variables defina `CARREGAR_DADOS_FICTICIOS=1`, `SENHA_ADMIN_TESTE` e `SENHA_FUNCIONARIO_TESTE` (senhas suas, **não** as do README: o comando recusa carregar na Vercel sem elas) e faça *Redeploy*. O `build.py` migra o banco e cria os dados fictícios e os usuários `admin_teste` e `funcionario_teste`. Depois pode apagar `CARREGAR_DADOS_FICTICIOS`; rodar de novo não duplica nada. (Alternativa pelo seu computador: defina `DATABASE_URL`, as duas senhas e rode `python manage.py popular_dados`.)

Limites conhecidos: arquivos enviados (fotos e documentos de alunos, comprovantes) ficam em `/tmp` e **somem** quando a função é reciclada; para produção real, use um armazenamento externo (S3, Vercel Blob). Os arquivos estáticos são servidos pela CDN da Vercel.

## Vip/Preparação (módulo)

App `vip_preparacao/` (menu "Vip/Preparação", sub-abas **Todas** e **Novo**, para Administrador e Funcionário). Controla veículos que entram para lavagem/estética (VIP) e/ou preparação.

- **Registro:** cliente, placa (antiga ou Mercosul, normalizada), marca/modelo/versão, cor (pop-up de amostras com o nome escrito), ano, chassi (17 caracteres sem I, O e Q), **serviços** (um ou mais itens), datas de preparação/VIP/devolução, previsão de pagamento, nota fiscal e observação. Obrigatórios: cliente, placa, pelo menos 1 serviço e data de preparação.
- **Vários serviços:** cada serviço é um **item** (serviço, valor guardado no item, observação curta). O pop-up tem caixas de seleção, busca e valor padrão; o mesmo serviço pode aparecer mais de uma vez (cada linha é um item). O total do registro é a soma dos itens (calculado em tempo real na tela e guardado em `RegistroVip.valor` por `regras.recalcular_total`). Só o Administrador altera os valores dos itens; depois de concluído, os itens ficam travados até reabrir. Adição, remoção e mudança de valor de itens vão para o histórico. O registro guarda os próprios dados do veículo: **não prende o carro ao cliente** (um cliente pode ter vários carros).
- **Etapa** (só etiqueta, calculada das datas): Aguardando preparação, Em preparação, VIP, Pronto para devolução (devolução hoje) e Devolução atrasada (devolução passou e não foi concluído). A regra está em `RegistroVip.etapa`.
- **Concluir** = serviço feito e pagamento recebido. Em uma transação (`vip_preparacao/regras.py`): usa o Veículo da mesma placa (de qualquer cliente) ou o cria e, **para cada item**, cria um Atendimento concluído e pago (tipo de serviço e valor do item; data = data de devolução, ou a do recebimento) e lança um Recebimento do mesmo valor pelas regras do Financeiro (mês fechado bloqueia). Assim o Dashboard por serviço e por categoria continua certo, e a soma dos recebimentos é sempre o total do registro. Se o Administrador mudar o total no pop-up, os itens são reajustados em proporção, em centavos, e o último absorve a diferença. O Dashboard passa a contar cada item como um serviço (o ticket médio fica por serviço, não por visita). Concluir duas vezes não duplica nada. Para concluir é preciso marca, modelo, ano e cor. **Reabrir** estorna todos os recebimentos (ficam registrados), reabre todos os atendimentos ("Em andamento") e registra tudo no histórico; ao concluir de novo, os mesmos atendimentos são reaproveitados. Remover um item de um registro reaberto **cancela** o atendimento dele (nunca apaga).
- **Previsão de pagamento** não entra em recebimentos, caixa nem resultado.
- **Permissões** (em `contas/permissoes.py`): os dois perfis criam, editam, concluem, reabrem e excluem; **só o Administrador altera os valores e edita um registro já concluído** (o Funcionário só acrescenta fotos de saída). Registro que já gerou atendimento não pode ser excluído (use a reabertura). Tudo é conferido no servidor.
- **Fotos** (10 de entrada e 10 de saída por registro): JPEG, PNG, WebP e **HEIC/HEIF (iPhone)**; o conteúdo é verificado com Pillow, a orientação é corrigida, a imagem é reduzida (lado maior 1920 px) e regravada em JPEG **sem EXIF (sem GPS)**, com miniatura. O navegador também reduz a foto antes de enviar (menos dados no celular). Limite por foto: 10 MB (`VIP_FOTO_MAX_MB`). No celular o campo oferece câmera ou galeria. Ficam em `arquivos_privados/vip/` com nome aleatório e só saem pela view `/vip/foto/<id>/<grande|mini>/`, que exige login e permissão.
- **Armazenamento:** `vip_preparacao/armazenamento.py`. Local por padrão; para produção, `FOTOS_STORAGE=s3` (Cloudflare R2/S3; ver o cabeçalho do arquivo; precisa de `pip install django-storages[s3]`). Em hospedagem de disco temporário (Vercel), as fotos locais se perdem a cada deploy.
- **Dados fictícios:** `python manage.py popular_dados` cria 15 registros (mistura de etapas, atrasados e 3 concluídos com recebimento), com fotos de exemplo geradas por código. Para recriar só esses: `python manage.py popular_dados --refazer-vip`.

## Cursos: lista de presença, ofício de aprovados e comprovante (só Administrador)
- Menu **Cursos** (rotas antigas `/alunos/...` redirecionam para `/cursos/...`), com as sub-abas Turmas e Alunos.
- Na turma: **Lista de presença** (PDF A4 paisagem, escolhendo o dia) e **Lista de aprovados** (ofício A4 retrato, com CPF e identidade mascarados no servidor). Os PDFs são gerados na hora (ReportLab), com `Cache-Control: no-store`, e cada emissão fica registrada (quem, quando, qual documento) sem CPF nem identidade.
- Dados da empresa e do instrutor: aba **Empresa** de Regravações (razão social, CNPJ, endereço, cidade, instrutor, "Resolução 65/2022" e o texto-modelo do ofício).
- **Comprovante de pagamento** por aluno (PDF/JPG/PNG, validado pelo conteúdo, nome aleatório, sem EXIF, download protegido). O certificado só é liberado com comprovante anexado e situação Aprovado.

## Agenda: compromissos, tags e eventos automáticos
- Calendário (FullCalendar) com Mês, Semana, Dia e Lista; clique num dia ou horário para criar um **compromisso**, clique no evento para editar em janela, arraste para mudar data/hora e estique para mudar a duração.
- **Tags** coloridas (aba Tags): nome + cor de uma paleta com contraste AA; 7 tags padrão (Vistoria, Regravação, Curso/Turma, Vip/Preparação, Pequenos reparos, Pessoal, Cobrança) que podem ser editadas, não excluídas. Legenda clicável filtra por tag; a busca procura em título, local, cliente e placa.
- **Eventos automáticos** (só leitura, com link): agendamentos de atendimentos, aulas/início/término das turmas, data agendada de Regravações, datas de Vip/Preparação, e na tag Cobrança as previsões de pagamento do VIP e os vencimentos de despesas em aberto. Cada fonte só aparece para quem pode ver o módulo.
- Aviso de conflito de horário (não bloqueia) e **PDF do dia/semana** (sem cliente, placa ou valores).
- Recomendado para depois: eventos que se repetem, arrastar eventos automáticos e lembretes.

## Cursos: Turmas, Alunos e Certificados (antigo módulo "Alunos")

Sub-abas **Alunos** e **Turmas** (mesmo componente `.abas` do Financeiro). O acesso continua na central de acesso (`ACESSO_POR_PERFIL`): por padrão o Funcionário **não** vê Alunos nem Turmas, e o servidor barra qualquer endereço sob `/alunos/` (telas, certificados e exportação).

- **Endereço do aluno:** `endereco` agora é a **Rua/logradouro** (mesmos dados, só o rótulo mudou), mais **Número**, **Bairro** e **Cidade** (opcionais). Cidade e bairro são padronizados ao salvar ("serra", " SERRA " e "Serra" viram "Serra"; ignora acento e maiúsculas e reaproveita a grafia que já existe) e o formulário sugere os valores já usados.
- **Cliente vinculado removido.** A migração informa quantos vínculos existiam. No Atendimento, o **cliente é opcional só em capacitação** (quem faz o curso é o aluno); nos demais serviços continua obrigatório. Dashboard (clientes novos/recorrentes e top clientes) ignora atendimentos sem cliente; "alunos atendidos" conta pelo aluno. Os números antigos não mudam, pois todo atendimento antigo já tinha cliente.
- **Turma:** nome/código único, início, término (opcional), instrutor, vagas (opcional), status escolhido (Planejada, Em andamento, Concluída, Cancelada), observações, quem criou e datas. A turma **não tem curso, horários, local nem carga horária**: isso é de cada aluno. Término antes do início é recusado; passar das vagas e status incompatível com as datas só **avisam**. Na Agenda a turma aparece o dia inteiro, do início ao término.
- **Curso e carga horária (no aluno):** o curso é um Tipo de serviço da categoria Capacitação (obrigatório no cadastro); a carga vem do curso e pode ser ajustada por aluno. Sigla, carga padrão e conteúdo programático são editados em Serviços. Para copiar o histórico das turmas antigas: `python manage.py copiar_curso_para_alunos` (simulação) e `--gravar` (preenche só o que está vazio; faça backup antes). Quem ficar sem curso aparece num aviso na lista de alunos.
- **Cursos oficiais (nomes padronizados):** Formação em Vistoria Veicular (CFVV), Reciclagem em Vistoria Veicular (CRVV) e Formação em Vistoria Cautelar (CFVC). Os nomes, as siglas, o valor, a carga e o conteúdo programático vêm do cadastro de **Serviços** (categoria Capacitação): o certificado ("curso de NOME"), o ofício (título e sigla do período), a lista de presença e os filtros leem o nome de lá. A migração `cadastros 0013` renomeia o mesmo registro de um curso que já seja um desses nomes escrito de outro jeito (maiúsculas, acentos), sem mesclar nem apagar, e cria só o curso de Cautelar, em branco (valor 0,00, sem carga e sem conteúdo): o Administrador preenche o **valor** (antes de cadastrar alunos, senão viram cortesia), a **carga horária** (o certificado exige) e, se quiser verso, o conteúdo programático. Cursos com outros nomes não são tocados.
- **Situação "Interessado":** não entra na lista de presença, no ofício nem no certificado.
- **Todo aluno tem uma turma** (uma por aluno; várias turmas ao longo do tempo fica para uma etapa futura). O cadastro tem busca de turma e "Cadastrar nova turma" sem perder o que foi digitado. Turma com alunos **não pode ser excluída**; aluno com atendimento também não. No detalhe da turma: alunos, contagem, mover para outra turma, adicionar aluno já cadastrado e os botões de certificado.
- **Migração:** os alunos que já existiam vão para a turma provisória **"Sem turma (migração)"**; a lista de alunos mostra um aviso e o filtro "Só alunos sem turma definida" para regularizar. Depois de esvaziada, a turma provisória pode ser excluída.
- **Certificado gerado (PDF):** o botão **Gerar certificado** (só Administrador; exige situação Aprovado e comprovante, também na URL direta) cria um A4 paisagem em vetor, com verso de conteúdo programático quando o curso tem. O PDF não é guardado (`no-store`); a emissão fica registrada com número `ano/sequência`, que se mantém na reemissão. Nome do centro, CNPJ, instrutor e assinatura (opcional) vêm da aba **Empresa**. Para usar um logotipo próprio no certificado, coloque `static/img/logo-certificado.png`. A fonte cursiva (Great Vibes, licença OFL) está em `cadastros/fontes/`.
- **Certificado assinado (anexo):** um arquivo por aluno (PDF, JPEG ou PNG; conteúdo verificado de verdade; limite `CERTIFICADO_MAX_MB`, padrão 10 MB; nome aleatório), em armazenamento privado, baixado só com login e permissão. Anexar, trocar, remover e baixar ficam no histórico. Na Vercel o disco é temporário: configure o S3/R2 antes de anexar de verdade.
- **Filtros** (com etiquetas, contagem, "Limpar filtros" e painel recolhível no celular): alunos por busca (nome, celular, e-mail, cidade, bairro), turma, curso (ou sem curso), situação, período, status da turma e certificado; turmas por busca, status, data de início, data de término, curso dos alunos, quantidade de alunos e certificados pendentes. O filtro por **CPF** (só Administrador, com ou sem pontuação, aceita parte) vai por formulário e fica na sessão: o CPF nunca entra no endereço nem nos logs de acesso. **Exportar CSV** (só Administrador; sem coluna de CPF) da lista filtrada.
- **Preparado para a importação dos alunos antigos** (a importação ainda não existe): `origem` (manual ou importado) e `importado_em` no aluno e na turma, campos de contato/endereço opcionais no banco e turmas com datas aproximadas. Para evitar duplicados na importação: CPF (já único) e, sem CPF, nome normalizado + celular (ou e-mail), com tela de conferência.
- **Dados fictícios:** `python manage.py popular_dados` cria turmas com alunos de cursos e cargas diferentes, interessados, alunos sem curso, com e sem comprovante, uma turma grande e dados de empresa de exemplo. Para regenerar o banco fictício do zero: `python manage.py limpar_dados_teste --confirmar` e depois `python manage.py popular_dados` (só em banco de desenvolvimento).

### Cobrança do curso, devedores e histórico do aluno
- **Valor do curso** fica no aluno (`valor_curso`), copiado do curso no cadastro; só o Administrador altera (desconto) e zero é cortesia (sem cobrança). **Alunos que já existiam** (importados ou cadastrados antes) são marcados por migração como **histórico** (`cobranca_ativa` desligada): não viram devedor nem recebimento. O Administrador liga a cobrança aluno a aluno no formulário. A importação de alunos antigos já marca como histórico.
- **Pagamento:** ao anexar o comprovante de um aluno que deve, a janelinha pede forma, data e a confirmação do valor; o arquivo e o Recebimento (categoria Capacitação, pelo mesmo `registrar_recebimento` dos outros módulos) são gravados na mesma transação. O aluno tem um só atendimento de curso, então anexar de novo, trocar o arquivo ou clicar duas vezes nunca duplica o recebimento. Mês fechado bloqueia tudo. Sem arquivo, o Administrador registra o pagamento com **motivo obrigatório** (o certificado continua exigindo o comprovante).
- **Devedor de curso:** cobrança ativa, valor maior que zero, situação Inscrito, Aprovado ou Reprovado e ainda não pago. Aparece em Devedores e na página inicial com a etiqueta "Curso". "Atrasado": a turma já terminou (sem término: mais de 30 dias do cadastro). Remover o comprovante **não** apaga o recebimento; a tela pergunta se quer estornar (motivo, histórico, bloqueado em mês fechado).
- **Histórico do aluno** (só Administrador): mesma base e mesmo componente do Vip/Preparação (`contas/historico_base.py`, `partials/linha_do_tempo.html`), do mais recente para o mais antigo, paginado. Só se acrescenta (editar ou apagar é barrado) e vale por qualquer caminho (tela, importação, comandos). CPF e RG nunca aparecem (só "CPF alterado"); contato e endereço também só dizem que mudaram; nome de arquivo nunca é gravado. Alunos antigos começam com "Histórico iniciado".
- **Certificado:** a frente tem só o bloco do instrutor, centralizado no rodapé (sem o bloco do aluno). A assinatura digitalizada fica no banco (nunca em pasta pública ou estática), é enviada em Regravações > Empresa e usada só no servidor ao gerar o PDF; sem assinatura, sai a linha em branco. Cada emissão registra quem emitiu no log e no histórico do aluno.

## Importação dos alunos antigos (comandos locais)

Duas etapas, ambas **locais** (sem OCR, IA nem serviços externos; dados reais nunca vão para o git: `Arquivos-Alunos/`, `importacao_local/` e `backups/` estão no `.gitignore`).

1. `python manage.py extrair_alunos_antigos "<pasta de origem>"` lê a pasta (só leitura) e gera `importacao_local/revisao_turmas.csv`, `revisao_alunos.csv` e um relatório só com contagens. Fontes: certificados `.pptx`/PDF com texto (período, carga horária, CPF) e certidões negativas em PDF com texto (nascimento, contato, endereço). O que não estiver claro fica em branco e marcado. Corrija as planilhas no Excel; a coluna `importar` aceita "não" para deixar uma linha de fora.
2. `python manage.py importar_alunos_antigos` é uma **simulação** (padrão). Com `--gravar` grava de verdade (antes copia o banco SQLite para `backups/`). Lê só as planilhas. É idempotente (aluno = CPF; sem CPF = nome + turma), grava uma transação por turma e marca `origem = importado` com a data. Duas turmas por pasta quando há Formação e Reciclagem (só as que existem). Pessoa repetida (mesmo CPF) entra uma vez, na turma mais recente, com as anteriores na observação. Turma sem data de início não é importada (pendência). Certificados e documentos **não** são importados nesta etapa.
   - **Desfazer:** restaure a cópia de `backups/` feita antes de gravar.
   - **Produção:** o comando recusa bancos que não sejam o SQLite local; só use `--banco-nao-local` num passo separado e aprovado, com backup do Neon.

### Documentos e certificados antigos

1. `python manage.py preparar_arquivos_antigos "<pasta de origem>" --pasta <pasta das planilhas>` cria **só no computador**, em `importacao_local/arquivos_prontos/`, cópias comprimidas por aluno, junta num PDF os vários arquivos de um mesmo campo e converte certificados `.pptx` (precisa do LibreOffice). Arquivo sem tipo reconhecido pelo nome fica de fora e é listado em `ficaram_de_fora.csv`. A pasta é recriada a cada execução; **confira antes de enviar**.
2. `python manage.py anexar_arquivos_antigos --pasta <pasta das planilhas>` simula; com `--gravar` anexa. Nunca substitui arquivo existente, então pode ser repetido. Para o site: `--banco-nao-local`, `DATABASE_URL` do banco online e `FOTOS_STORAGE=s3` (o comando recusa combinações que deixariam o arquivo no lugar errado).

## Armazenamento de arquivos no Cloudflare R2

Todos os arquivos enviados (fotos do Vip, anexos de Regravações, certificados e documentos dos alunos, comprovantes) usam a mesma configuração (`vip_preparacao/armazenamento.py`): pastas locais por padrão, ou um bucket **privado** no R2 com `FOTOS_STORAGE=s3`. Os arquivos continuam saindo só pelas telas com login (não há link público).

1. Crie a conta na Cloudflare e ative o **R2** (pede um cartão; há uma cota gratuita mensal, confira o preço atual).
2. Em **R2 > Create bucket**, crie o bucket (ex.: `vap-arquivos`). **Não** ative acesso público nem domínio público.
3. Em **R2 > Manage API tokens**, crie um token com permissão **Object Read & Write** limitado a esse bucket. Guarde o *Access Key ID*, o *Secret Access Key* e o endereço `https://<ID_DA_CONTA>.r2.cloudflarestorage.com`.
4. Teste no seu computador: preencha no `.env` (que **não** vai para o git) as variáveis abaixo e rode `python manage.py testar_armazenamento`.
   ```
   FOTOS_STORAGE=s3
   FOTOS_S3_BUCKET=vap-arquivos
   FOTOS_S3_ENDPOINT=https://<ID_DA_CONTA>.r2.cloudflarestorage.com
   FOTOS_S3_ACCESS_KEY=...
   FOTOS_S3_SECRET_KEY=...
   FOTOS_S3_REGION=auto
   ```
   Depois do teste, volte `FOTOS_STORAGE=local` no `.env` para o desenvolvimento não gravar no bucket de produção.
5. Na hospedagem (Vercel: *Settings > Environment Variables*), cadastre as mesmas variáveis e faça *Redeploy*. O build testa o bucket e falha se as chaves estiverem erradas (o site anterior continua no ar).

Observações: arquivos já enviados ao site antes disso (no disco temporário da Vercel) não são recuperáveis; na Vercel cada envio continua limitado a cerca de 4,5 MB; as chaves nunca vão para o código, o git ou mensagens.

## Publicar no Render

O `render.yaml` descreve o serviço; o banco continua sendo o **mesmo Neon** (nada é migrado) e os arquivos vão para o **R2**.

1. Faça um backup do banco no Neon.
2. Crie a conta no [Render](https://render.com), conecte o GitHub e use **New > Blueprint**, escolhendo este repositório.
3. Preencha o que a tela pedir: `DATABASE_URL` (a mesma da Vercel; no Neon: *Connect*), `FOTOS_S3_BUCKET`, `FOTOS_S3_ENDPOINT`, `FOTOS_S3_ACCESS_KEY` e `FOTOS_S3_SECRET_KEY` (as do seu `.env`). A `SECRET_KEY` é gerada pelo Render (todos precisarão entrar de novo).
4. O build instala tudo, junta os arquivos estáticos, **testa o R2** e aplica as migrações. Se algo falhar, o log diz o quê.
5. Abra o endereço `https://<nome>.onrender.com`, entre, e envie uma foto fictícia para conferir. Usuários e dados são os mesmos do banco.
6. Só depois de conferir, desligue o projeto na Vercel (para não ficar com dois sites gravando no mesmo banco).

Domínio próprio: acrescente-o em `ALLOWED_HOSTS` e em `CSRF_TRUSTED_ORIGINS` (https://seudominio.com.br). O plano e o preço mudam com o tempo: confira no site do Render. O sistema **não sobe** no Render sem `FOTOS_STORAGE=s3` e `DATABASE_URL`, de propósito, para não perder dados.

## Acesso por módulo (Funcionário restrito)

O Funcionário **só enxerga Clientes, Serviços e Vip/Preparação**. Os outros módulos (Início, Alunos, Veículos, Atendimentos, Agenda, Dashboard, Financeiro e o admin do Django) ficam **ocultos, não apagados**: o código, os dados e as permissões do banco continuam como estão.

- **Um só lugar:** `contas/permissoes.py` (`ACESSO_POR_PERFIL`). Para liberar de novo um módulo ao Funcionário, acrescente o nome dele na lista (ex.: `"agenda"`). Nenhuma view nem template muda: o menu, a página inicial, os links e o bloqueio leem dessa mesma fonte (`contas/acesso.py`).
- **Bloqueio no servidor:** um middleware barra por prefixo de URL (telas, JSON, gráficos, CSV, downloads), então endereço digitado à mão devolve a página **403** com a identidade da empresa e o link para a página inicial do perfil. Um teste falha se surgir uma rota fora dos módulos conhecidos (rota sem barreira).
- **Página inicial do Funcionário:** `/` e o login levam ao Vip/Preparação (`PAGINA_INICIAL_POR_PERFIL`). O Administrador mantém a página inicial de sempre.
- **Dentro dos módulos permitidos:** o autocompletar de cliente, o pop-up de serviços e o preenchimento do veículo pela placa continuam funcionando e devolvem só o necessário. No detalhe do cliente o Funcionário vê contato, veículos (só texto) e registros Vip sem valores; some o histórico de atendimentos, o total gasto, o próximo agendamento e todo link para módulo oculto. Avisos que citam o Financeiro também não aparecem para ele (a conclusão continua lançando o recebimento por baixo).
- **Serviços:** o Funcionário consulta (com o valor padrão) e **cadastra** serviços; editar e excluir continuam só com o Administrador. Fica registrado quem cadastrou.

## Cadastrar usuários (login e senha)

Pelo painel `/admin/`, como **Administrador** (conta com "Membro da equipe" marcado): **Usuários → Adicionar usuário**, informe usuário e senha, salve e, na tela seguinte, escolha o **grupo** (Funcionário ou Administrador) e salve de novo. Sem grupo o usuário não enxerga nenhum módulo. O Administrador comum vê, cria e altera usuários, mas não vira superusuário, não mexe em superusuários e não exclui (desative com "Ativo"). As permissões são aplicadas a cada `migrate` (inclusive no deploy da Vercel).

## Limpar os dados de teste e colocar em uso

`python manage.py limpar_dados_teste` mostra o que seria apagado; com `--confirmar` apaga clientes, alunos (com turmas e certificados), veículos, atendimentos, agendamentos, recebimentos, despesas, fechamentos, auditoria, registros Vip (com fotos) e os tipos de serviço. **Fica** o resto: usuários (menos o fictício `funcionario_teste`), grupos, categorias de despesa e horário de funcionamento. Na Vercel: defina `LIMPAR_DADOS_TESTE=SIM`, faça *Redeploy* e depois apague a variável (o comando só age se os dados fictícios ainda existirem, então deixá-la ligada não apaga dados reais). Não deixe `CARREGAR_DADOS_FICTICIOS` ligada junto. Depois da limpeza, cadastre os serviços reais em **Serviços**.

## Repasse Serviços (pequenos reparos; só o Administrador)

Nos serviços de **Pequenos reparos** só uma parte do valor (padrão **20%**) é receita da VAP; o resto (**80%**) é de uma
empresa terceirizada e precisa ser repassado. Os demais serviços continuam 100% da VAP.

- **Aba "Repasse Serviços"** (`/repasse-servicos/`, antiga "Veículos"; `/veiculos/` redireciona para ela): lista dos pequenos
  reparos concluídos, com Valor recebido, Valor VAP, Total a repassar, situação do pagamento e do repasse, totais do filtro,
  busca e filtros, e exportação em CSV e PDF (sem dados do cliente). O cadastro de veículos continua em `/veiculos/cadastrados/`
  (botão na tela de Clientes).
- **Percentual e nome da empresa**: tela "Configuração do repasse" (`/repasse-servicos/configuracao/`). Nunca ficam no código.
  Mudar o percentual vale só para os próximos pagamentos: cada recebimento guarda o percentual da época.
- **Regra de cálculo** (`financeiro/repasse.py`): VAP = valor × percentual (meio para cima, 2 casas); repasse = valor − VAP.
  `Recebimento.valor` continua sendo o dinheiro que entrou; a receita da VAP é o valor menos a parte de terceiros.
- **Repasses a pagar** (Financeiro > Repasses): "A repassar" / "Repassado", em lote, com data, forma e quem registrou;
  estorno com motivo. Não é despesa nem receita. No **fluxo de caixa** o repasse aparece como saída na data do pagamento.
- **Dados antigos**: `python manage.py corrigir_repasse_pequenos_reparos` só simula; `--gravar` cria a divisão dos recebimentos
  antigos de meses abertos (não altera os recebimentos). Meses fechados nunca são gravados: o comando só mostra a diferença.

## Regravações (módulo só do Administrador)

App `regravacoes/` (menu **Regravações**, **Parceiros** e **Técnicos**; abas **Todas**, **Novo** e **Empresa**). Registra solicitações de regravação de motor e/ou chassi e emite a **Declaração de Serviço** e o **Recibo de Pagamento** em PDF. Por padrão **só o Administrador** vê o módulo (central de acesso: `ACESSO_POR_PERFIL`); para liberar ao Funcionário, acrescente `"regravacoes"` à lista dele. Se liberar, ele já tem guardadas as permissões finas: vê, cria, edita, conclui/recebe e emite documentos; **não** altera valor, não gerencia técnicos, parceiros nem empresa, não exclui, não reabre e não edita o que já foi lançado (`REGRAVACAO_EXTRAS_*` em `contas/permissoes.py`).

- **Registro:** parceiro indicador (opcional), cliente indicado, veículo (placa antiga ou Mercosul, preenchida pelo cadastro de veículos; ano/modelo AAAA/AAAA; cor pelo mesmo pop-up do Vip; chassi de 17 caracteres; número do motor), proprietário (como consta no documento; marca "o proprietário é o próprio cliente"), serviço (motor, chassi ou os dois), datas, valor (em branco, só o Administrador define), técnico e recebimento (Pendente ou Recebido, com forma e data).
- **Status (calculado):** Cancelada > Concluída (data do serviço + técnico) > Agendada (data agendada) > Solicitada. Sem sincronização com a Agenda por enquanto.
- **Parceiro e clientes indicados:** o parceiro fica em cada regravação. A tela do parceiro mostra quantos **clientes** ele indicou (sem repetir), as regravações (sem canceladas) e, para o Administrador, o total faturado nas concluídas e recebidas, com filtro por período. Não há comissão.
- **Financeiro:** **concluída e recebida** lança, numa transação atômica, o Atendimento concluído e pago (um só, com o valor total) e o Recebimento, igual ao Vip. Tipo de serviço usado: o que você escolher na aba **Empresa** para motor, chassi e motor+chassi (botão "Criar os 3 tipos de serviço padrão" se não existirem). Não duplica, respeita mês fechado e cria o Veículo se faltar. **Reabrir** (só Administrador) estorna o recebimento e reabre o atendimento; concluída e recebida fica travada.
- **Anexos:** Autorização de Motor e de Chassi (exigidas conforme o serviço), Documento do Veículo, Laudo ECV e Recibo anexado. PDF, JPEG, PNG ou WebP até 10 MB (`REGRAVACAO_ANEXO_MAX_MB`); o conteúdo é verificado de verdade (PDF com `pypdf`, sem scripts; imagem com Pillow, sem EXIF/GPS, orientação corrigida). Ficam no armazenamento privado (o mesmo do Vip: local ou S3 por variável de ambiente), com nome aleatório, e só saem por `/regravacoes/anexo/<id>/` com login e permissão. Autorização pendente aparece por ícone e texto e **bloqueia a Declaração**.
- **Documentos em PDF (ReportLab, Python puro):** a emissão confere o que falta e explica em português. A numeração é por tipo e ano (2026/0001), com trava de linha e restrição única no banco. O PDF emitido é guardado no **banco** (cópia fiel). Se os dados mudarem, uma nova emissão gera um documento com **número novo** que "substitui" o anterior, que fica marcado como substituído e nunca é apagado; se nada mudou, o botão só baixa a cópia já emitida. Emissões e downloads vão para o histórico.
- **Onde editar o texto:** `regravacoes/documentos/texto_declaracao.py` (declaração) e `texto_recibo.py` (recibo). **Dados da empresa** (razão social, CNPJ, endereço, telefones, cidade, rodapé, logo e responsável do recibo): aba **Empresa**, no sistema (nada disso fica no código). A assinatura em imagem (técnico e responsável do recibo) fica para uma próxima etapa; hoje a linha de assinatura sai em branco com nome e função.
- **Dados fictícios:** `python manage.py popular_dados` cria 12 regravações (motor, chassi e ambos; agendadas, concluídas, recebidas e pendentes), 4 parceiros, 3 técnicos, uma empresa de EXEMPLO, anexos gerados por código e alguns documentos emitidos. `--refazer-regravacoes` recria só esses. `limpar_dados_teste` também os apaga (e a empresa de exemplo, nunca uma empresa real).
- **Hospedagem online:** na Vercel o disco é temporário, então os **anexos** se perdem a cada deploy até haver armazenamento externo (`FOTOS_STORAGE=s3`); os **PDFs emitidos** ficam no banco e não se perdem.

## Estrutura

```
config/      configurações do Django (settings lê o .env) e URLs
contas/      login/logout, página inicial, grupos e comandos (criar_grupos, popular_dados)
cadastros/   Cliente, Aluno, Turma, Certificado, Veículo (modelos, formulários, filtros, validadores, views)
  crud.py    views genéricas de CRUD reutilizadas por todos os cadastros
servicos/    Tipo de serviço
atendimentos/ Atendimento, HistoricoAtendimento, regras, formulário e telas
dashboard/   services.py (cálculos), periodos.py, graficos.py, views e CSV
regravacoes/  Regravações: parceiros, técnicos, empresa, anexos, documentos PDF (documentos/), numeração
vip_preparacao/  Registro VIP/Preparação, fotos, histórico, regras.py (conclusão), fotos.py (Pillow), armazenamento.py
financeiro/  Recebimento, Despesa, categorias, fechamento de mês, regras.py (gravações), services.py (cálculos), graficos.py
agenda/      Agendamento, horário de funcionamento, regras (regras.py), calendário e pendências
templates/   HTML (base.html tem o menu lateral)
static/css/  tokens.css (cores, vidro, tipografia, espaços), base.css (layout e componentes), modulos.css (início, agenda, dashboard, financeiro), impressao.css
static/vendor/ Chart.js, FullCalendar e fontes (Inter, Barlow Condensed) locais, com licenças
static/icons/ sprite.svg (ícones Lucide) · static/img/ logo, favicon
```

Para mudar o visual, altere `static/css/tokens.css`; os templates usam apenas classes semânticas.

## Banco de dados

Padrão: SQLite (`db.sqlite3`). Para PostgreSQL, defina no `.env`:

```
DATABASE_URL=postgres://usuario:senha@servidor:5432/nome_do_banco
```

Em produção também use `DEBUG=False`, uma `SECRET_KEY` própria e `ALLOWED_HOSTS` com o domínio.

## Privacidade (LGPD)

- Listagens mostram só o necessário (ex.: cliente: nome, telefone, nº de veículos).
- CPF/CNPJ aparece mascarado na tela de detalhe.
- Documentos dos alunos (foto, antecedentes, certidões etc.) ficam na pasta `media/` (fora do git) e só são abertos por usuários logados com permissão, pela rota protegida `/alunos/<id>/documento/<campo>/`. Aceita PDF/JPG/PNG até 5 MB; os arquivos recebem nomes aleatórios e são apagados do disco quando o aluno é excluído ou o arquivo é removido. **Em produção, a pasta `media/` precisa de armazenamento persistente e backup.**
- O repositório não contém dados reais; `popular_dados` usa apenas dados inventados.
- `.env` e `db.sqlite3` estão no `.gitignore`.

## Próximas etapas

6. Interface (feita)
