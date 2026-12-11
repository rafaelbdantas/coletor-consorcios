# Coletor de consórcios — prova de conceito v0.1

Coleta local sem IA, sem Codex, sem servidor. 42 sementes fornecidas pelo solicitante, 20 CE e 22 BA. O nome dos consórcios da Bahia é representado pelo código original até validação institucional. **Não é uma implementação final validada nos 42 portais.**

## Windows
Instale Python 3.11 ou 3.12 (python.org). Extraia o ZIP para uma pasta local. Abra PowerShell nessa pasta. Execute:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\instalar.ps1
```

Se preferir, execute manualmente `py -3 -m venv .venv` e `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`.

## Primeira coleta controlada

```powershell
.\.venv\Scripts\python.exe crawler.py scan --entity ceara/cisvale --max-pages 30
.\.venv\Scripts\python.exe crawler.py download --entity ceara/cisvale --max-pages 30
```

O limite conta itens da fila por entidade em cada execução. O scan evita baixar URLs reconhecidas como arquivos, mas pode receber o início de respostas de tipo desconhecido para identificar o formato. O download retoma os candidatos do scan. Ctrl+C interrompe; repita o comando para continuar. O banco guarda o progresso. Não execute duas instâncias no mesmo diretório.

```powershell
.\.venv\Scripts\python.exe crawler.py scan --max-pages 50
.\.venv\Scripts\python.exe crawler.py download --entity bahia/290070 --max-pages 50
.\.venv\Scripts\python.exe crawler.py report
.\.venv\Scripts\python.exe crawler.py retry --entity ceara/cisvale --max-pages 30
```

Após revisar os resultados e as restrições de cada site, omita `--max-pages` para esgotar a fila acessível. Use `--out D:\Acervo-Consorcios` em todos os comandos se quiser outro destino. `--delay` define intervalo mínimo em segundos, padrão 1,5. O modo `--browser` é experimental, usa Edge instalado e só renderiza rotas hash identificadas; não interage com formulários ou APIs POST. Não habilite antes de revisar o escopo. Não executa páginas em segundo plano.

## Portais vinculados
`03-Relatorios/external.csv` lista candidatos descobertos; não são seguidos automaticamente. Inclua fontes verificadas em `approved_sources.json`, por entidade. Exemplo fictício:

```json
{"ceara/cisvale":["https://exemplo.invalid/entidade/123"]}
```

Use prefixo de caminho específico e parâmetros que identifiquem o consórcio. Nunca autorize a raiz de um portal compartilhado. Links do próprio servidor SESAB que não tenham o código da entidade também podem exigir aprovação. Rode scan/download novamente após editar a configuração. Não use o arquivo de configuração com fontes não verificadas. Redirecionamentos fora do escopo são registrados como falhas. Não contorne robots.txt nem bloqueios; em HTTP 429 interrompa a coleta daquele domínio e aguarde o prazo indicado antes de retentar.

## Preparação offline
PDFs válidos são copiados para `02-PDFs-Para-IA`; páginas sem texto são sinalizadas. Para conversão opcional instale LibreOffice localmente; para OCR instale OCRmyPDF, Tesseract e idioma português conforme instruções oficiais das ferramentas. OCR pode exigir WSL2; esta versão não configura WSL automaticamente. Execute:

```powershell
.\.venv\Scripts\python.exe prepare.py
.\.venv\Scripts\python.exe prepare.py --ocr
```

Conversão de Word/Excel/CSV e imagens é experimental, não validada nesta entrega. Não garante layout das tabelas. ZIPs e HTML documental não são convertidos nesta versão. Originais preservados. Nunca execute os arquivos baixados. Mantenha acervo privado; dados públicos podem conter informações pessoais. Não envie automaticamente a serviços externos.

## Relatórios
`queue.csv`: status por URL; `external.csv`: fontes candidatas; `documents.csv`: origem, hash, caminho e status de preparação; `observations.csv`: alertas de cobertura. Arquivos são agrupados por entidade; classificação por categoria/ano ainda não implementada. `done` significa que a URL foi processada, não que todos os documentos do portal foram encontrados. PDF sem texto pode ter página em branco. Validação por PyMuPDF não substitui inspeção visual.

## Limitações
Motor HTTP genérico com regra especial SESAB, não Scrapy nem seis adaptadores validados. Não há interface gráfica nem executável empacotado. Não implementa filtros de formulário, sitemaps, APIs específicas, expansão de ZIP, OCR instalado automaticamente, extração HTML para PDF ou descoberta externa exaustiva. A POC usa fila SQLite, deduplicação por entidade e SHA-256, limitação de tamanho (512 MiB), retries e respeito a robots. Alguns servidores com robots redirecionado/indisponível serão bloqueados conservadoramente. Os testes usam servidor HTTP local; os 42 portais reais, o Edge no Windows, a conversão e o OCR ainda precisam de validação. Nenhuma coleta real em massa foi feita. Use o relatório como diagnóstico para evoluir adaptadores, não como certificado de completude.
