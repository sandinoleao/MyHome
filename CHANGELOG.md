# Changelog

Mudanças do MyHome. A versão fica no arquivo `VERSION`; ao mudar no `main`, o workflow
**Release** publica o release `vX.Y.Z` com as notas da seção correspondente e a imagem Docker.

## [1.5.0] - 2026-12-18

### Adicionado

- Tipo de cada relé escolhido pelo administrador na página do aparelho: **Automático**, **Luz** ou
  **Tomada ou interruptor** (ex.: Sonoff Basic que acende uma lâmpada comum). A escolha vale na Visão geral
  (ícone, cor, "luzes acesas"), na página, nos agendamentos e no app; pela API, `relay_types` no
  `PATCH /api/devices/<id>`.

### Corrigido

- Tasmota com `SetOption30 1` (relés tratados como luz, como no Home Assistant) agora aparece como luz.

## [1.4.0] - 2026-12-18

### Adicionado

- **Samsung SmartThings**: aparelhos da conta SmartThings (eletrodomésticos e TVs Samsung e aparelhos de outras
  marcas ligados a um hub SmartThings) pela API oficial, com login **OAuth** em
  **Configurações › Samsung SmartThings**.
  - O administrador cria um app OAuth na própria conta (SmartThings CLI) e entra com a Samsung uma vez; o
    MyHome renova o acesso (24 h) sozinho e guarda o refresh token novo. Se o retorno automático não
    funcionar, dá para colar o endereço final do login.
  - Controles montados pelas capabilities: liga/desliga (também nos agendamentos), brilho, temperatura de cor,
    cor, modo, ventilação e temperatura do ar-condicionado e da geladeira (na faixa que o aparelho informa),
    fechadura, porta, persiana, válvula, volume, entrada e reprodução da TV, robô aspirador, lavadora e mais.
  - Medidas (temperatura, umidade, luminosidade, potência, energia, bateria, qualidade do ar, tempo
    restante) no histórico; porta, presença, vazamento, fumaça, fechadura e estado da máquina no diário.
  - Cartão com ícone do tipo e resumo (`Acesa · 60%`, `Fechado · 24,5°C`, `Ligado · Lavando · 35 min`); luzes
    contam em "luzes acesas".
  - Estado lido a cada 90 segundos e logo depois de cada comando; aparelho fora do ar fica offline; limite
    de chamadas espera 5 minutos.
- App Android: aparelhos SmartThings, com luzes como luzes e novos ícones (TV, fechadura, porta, sensores).

### Corrigido

- Página do aparelho: a cor do tipo (luz acesa, tomada ligada…) não aparecia no cabeçalho nem nos controles.

## [1.3.0] - 2026-12-18

### Adicionado

- **LG ThinQ**: eletrodomésticos LG da conta do app LG ThinQ, pela API oficial da LG (ThinQ Connect) com o
  token pessoal informado em **Configurações › LG ThinQ** (o token nunca volta para a página).
  - O MyHome lê o perfil de cada aparelho e monta medidas e controles a partir dele, sem depender do modelo:
    liga/desliga, modos, temperatura desejada, ventilação, opções de ligar/desligar e números com faixa.
  - Cartão na Visão geral com ícone do tipo (ar-condicionado, lavadora, geladeira…) e resumo
    (`Ligado · Refrigerar · 27,5°C`, `Em funcionamento · 35 min`).
  - Liga/desliga pelo mesmo caminho dos Tasmota: cartões, app e **agendamentos**.
  - Temperaturas e tempos no histórico; ligou/desligou, mudança de estado e porta no diário, com quem mandou.
  - Estado lido a cada 2 minutos e logo depois de cada comando; aparelho sem internet fica offline; limite de
    chamadas da LG espera 15 minutos antes de tentar de novo.
- API: `POST /api/devices/<id>/property` e os campos `icon`, `type_name`, `status` e `properties` dos aparelhos
  LG ([docs/API.md](docs/API.md)).
- App Android: aparelhos LG na Visão geral e controles na página do aparelho.

## [1.2.0] - 2026-12-18

### Adicionado

- **Configurações › Broker MQTT**: o administrador define endereço, porta, usuário e senha do broker na
  página. O MyHome guarda no banco e se reconecta na hora ao salvar, sem reiniciar, e mostra se conectou.
  Endereço vazio desliga o MQTT (só os aparelhos HTTP continuam). A senha nunca volta para a página: em
  branco mantém a atual, e há a opção **Remover a senha**.

### Removido

- Variáveis de ambiente do broker (`MYHOME_MQTT_HOST`, `MYHOME_MQTT_PORT`, `MYHOME_MQTT_USER` e
  `MYHOME_MQTT_PASSWORD`): o contêiner é criado sem elas.

### Atualizando

- Quem usava essas variáveis precisa informar o broker uma vez em **Configurações › Broker MQTT** depois de
  atualizar; até lá, o MyHome fica sem MQTT.

## [1.1.0] - 2026-12-17

Primeira versão do **app Android** do MyHome, publicado junto do servidor (`myhome-v1.1.0.apk`).

### Adicionado

- App Android (Android 8 ou mais novo), com o mesmo visual do MyHealth e da página do MyHome (Material 3,
  fonte Poppins, cores do sistema no Android 12+ e modo escuro):
  - **Entrar** com o endereço do servidor, usuário e senha. O servidor gera uma chave só para o aparelho,
    que aparece (e pode ser revogada) em **Conta › Chaves de API**.
  - **Início**: cartões por cômodo como na página, com o resumo de luzes acesas, aparelhos ligados,
    potência e aparelhos offline. Toque no ícone liga e desliga; toque no cartão abre o aparelho;
    persianas com abrir, parar e fechar.
  - **Aparelhos**: lista com busca, estado, modelo e IP (e os ignorados, se quiser).
  - **Página do aparelho**: relés, brilho, temperatura de cor, branco, cor (cores prontas e matiz),
    persianas, medidas, histórico em gráfico (6 h, 24 h, 7 e 30 dias), informações e diário recente.
  - **Energia** (7, 14 ou 30 dias), **Diário** agrupado por dia e **Agenda** (o administrador liga,
    desliga e apaga agendamentos).
  - Tudo atualiza ao vivo pelos eventos do servidor enquanto o app está aberto, com reconexão automática.
- O workflow **Release** compila, testa e assina o APK e o anexa ao release.

## [1.0.0] - 2026-12-17

Primeira versão do servidor MyHome.

### Adicionado

- Conexão ao broker MQTT (o mesmo do Home Assistant) e descoberta automática dos Tasmota pela descoberta
  nativa (`tasmota/discovery`, `SetOption19 0`) ou pelas mensagens `tele`/`stat` (o MyHome pede `Status 0`
  aos aparelhos desconhecidos). FullTopic personalizado é aceito.
- Aparelhos só por HTTP (sem MQTT): adicionados por IP e consultados a cada 30 segundos.
- **Visão geral** no estilo do Home Assistant: cartões por cômodo para luzes, tomadas, persianas e sensores;
  toque no ícone liga e desliga, toque no cartão abre o aparelho. Tudo atualiza ao vivo.
- Página do aparelho: relés, brilho, temperatura de cor, cor, persianas, sensores, histórico em gráfico
  (24 h, 7 dias, 30 dias, 1 ano), diário e informações (IP, MAC, firmware, Wi-Fi, tempo ligado).
- **Energia**: potência atual, consumo de hoje e consumo por dia das tomadas e medidores.
- **Diário** com ligou/desligou (e quem mandou), online/offline e aparelhos novos.
- **Agendamentos**: ligar, desligar, alternar, brilho, cor, temperatura de cor, persiana ou comando Tasmota
  num horário, nos dias da semana escolhidos.
- Cômodos (ordem definida pelo administrador), nomes próprios para aparelhos e relés, aparelhos ocultos e ignorados.
- Login com vários usuários: **administrador** (aparelhos, cômodos, agendamentos, usuários e console) e
  **usuário** (vê e controla os aparelhos).
- API JSON com chaves de API e eventos ao vivo (Server-Sent Events), pronta para o futuro app Android
  ([docs/API.md](docs/API.md)).
- Imagem Docker `ghcr.io/sandinoleao/myhome` (amd64 e arm64) publicada a cada release.
