# GeoComex — Espacializador de Comércio Exterior (Comex Stat / MDIC) para QGIS

[![QGIS 3.28+](https://img.shields.io/badge/QGIS-3.28%2B%20%7C%204.x-brightgreen.svg)](https://qgis.org)
[![Python 3](https://img.shields.io/badge/Python-3.9%2B-blue.svg)](https://www.python.org/)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)

O **GeoComex** é um plugin de código aberto para o **QGIS 3 e QGIS 4 (PyQt6 / Qt6)** que automatiza a consulta, agregação municipal, cartografia temática e espacialização das estatísticas oficiais do comércio exterior brasileiro (**MDIC/SECEX — Comex Stat**).

---

## Principais Funcionalidades

- **Conexão Direta aos Dados Abertos do MDIC**: Baixa e processa em *streaming* os arquivos brutos oficiais municipais (`EXP_ANO_MUN.csv` e `IMP_ANO_MUN.csv`), cobrindo séries históricas de **1997 até o ano corrente**.
- **Cache Local Inteligente**: Arquivos históricos ficam armazenados em `~/.geocomex/cache_mdic`, permitindo consultas instantâneas sem re-download. O ano corrente é atualizado periodicamente para incorporar novos meses publicados pelo MDIC.
- **Tradução Automática de Códigos Territoriais**: Converte os códigos de domicílio fiscal municipal do MDIC para o **geocódigo IBGE oficial de 7 dígitos** em 100% dos municípios válidos.
- **Dicionários Nativos Integrados**:
  - **Países Parceiros (`PAIS.csv`)**: Tradução de códigos para nomes oficiais (China, Estados Unidos, Argentina, Países Baixos, etc.).
  - **Sistema Harmonizado (`NCM_SH.csv` e `NCM.csv`)**: Seleção múltipla (cesta de produtos SH4), busca por código ou nome para capítulos (**SH2**) e posições (**SH4**), além de filtro oficial por **Fator Agregado** (`Básicos`, `Semimanufaturados`, `Manufaturados`, `Operações Especiais`).
- **Variáveis Mapeadas**:
  - **Exportações** e **Importações** em valor (US$ FOB) e peso (kg líquido).
  - **Balança Comercial**: Saldo comercial (`EXP - IMP`) e Corrente de comércio (`EXP + IMP`).
  - **Pauta Exportadora**: Identificação automática do **Produto Principal** exportado por cada município e o percentual de concentração.
  - **Parceiros Globais**: Identificação do principal país de destino das exportações e de origem das importações.
- **Cartografia Temática de Alto Padrão**:
  - **Círculos Proporcionais no Centroide (Graduados)**: Pilha de duas camadas coordenadas (base poligonal neutra + pontos no topo), centroide único mesmo em municípios insulares/multipart (ex.: Florianópolis) e ordenação decrescente por volume (`OrderBy` DESC).
  - **Mapa Bipolar de Balança Comercial**: Representação visual do saldo municipal com divergência entre Déficit (vermelho) e Superávit (verde).
  - **Mapa Coroplético Graduado**: Quantis e faixas equilibradas com **8 paletas de cores** configuráveis.
  - **Mapa Categórico de Produtos e Países**: Paletas áureas com agrupamento automático de produtos raros em "Outros".
- **Relatórios, Tabelas e Gráficos Integrados (Aba 3)**:
  - Séries temporais de balança comercial, corrente de comércio e volume físico.
  - Rankings municipais, principais produtos (`SH4`/`SH2`), composição por Fator Agregado e balança bilateral com parceiros comerciais.
  - Exportação em **PNG de alta resolução (240 DPI)** com pré-visualização no diálogo, planilhas **CSV** e relatório autônomo em **HTML** (requer `matplotlib` e `numpy`, já incluídos nas distribuições padrão do QGIS).
- **Exportação de Dados e Layouts**:
  - Geração opcional de planilha CSV diretamente da aba de mapa.
  - Modelos de compositor A4 (`templates/GeoComex_A4_Horizontal.qpt` e `GeoComex_A4_Vertical.qpt`) e script auxiliar para o Console Python ([scripts/gerar_layout_qgis.py](scripts/gerar_layout_qgis.py)).

---

## Instalação

### Opção 1: Pelo Gerenciador de Complementos do QGIS (Recomendado)
1. No QGIS, acesse o menu **Complementos -> Gerenciar e Instalar Complementos...**
2. Busque por **GeoComex** e clique em **Instalar Complemento**.

### Opção 2: Instalação Manual via ZIP
1. Baixe o arquivo `geocomex_qgis.zip` da seção de [Releases](https://github.com/duduluiss/geocomex-qgis/releases).
2. No QGIS, acesse **Complementos -> Gerenciar e Instalar Complementos -> Instalar a partir de um ZIP**.
3. Selecione o arquivo baixado e confirme a instalação.

---

## Como Usar

1. Clique no ícone do **GeoComex** na barra de ferramentas ou acesse **Vetor -> GeoComex - Comex Stat**.
2. **1. Recorte territorial e temporal**:
   - Selecione a **Unidade da Federação (UF)** desejada ou escolha o **Brasil inteiro**.
   - Escolha o(s) **ano(s)** da consulta (múltiplos anos são somados) e o intervalo de **meses** (1 a 12).
3. **2. Filtros opcionais**:
   - Digite parte do nome de um produto ou código SH2/SH4 (ex.: `soja`, `0207 - Carnes de aves`, `8708 - Autopeças`) para filtrar as mercadorias.
   - Digite o nome de um país parceiro (ex.: `China`, `Estados Unidos`) para ver o comércio direcionado a esse destino.
4. **3. Variável e simbologia**:
   - Escolha a variável a ser mapeada (Exportações, Importações, Saldo da Balança, Corrente de Comércio, Produto Principal, etc.).
   - Escolha a técnica cartográfica (Círculos Proporcionais ou Mapa Coroplético).
   - Marque a opção de exportar CSV se desejar a tabela consolidada.
5. Clique em **Consultar e gerar camada no QGIS**. O plugin fará o download em segundo plano e aplicará o mapa temático automaticamente no painel de camadas.

---

## Fontes Oficiais

- **Estatísticas de Comércio Exterior**: Ministério do Desenvolvimento, Indústria, Comércio e Serviços (**MDIC / SECEX** — [Comex Stat](https://comexstat.mdic.gov.br/)).
- **Malhas Territoriais Municipais**: Instituto Brasileiro de Geografia e Estatística (**IBGE** — API de Malhas v3).

---

## Licença e Autoria

- **Autor**: Luís Eduardo Araújo de Souza (<luisaraujodesouza.geo@gmail.com>)
- **Licença**: GNU General Public License v3.0 ([GPL-3.0](LICENSE))
