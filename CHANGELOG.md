# Changelog

Mudanças do MyHome. A versão fica no arquivo `VERSION`; ao mudar no `main`, o workflow
**Release** publica o release `vX.Y.Z` com as notas da seção correspondente e a imagem Docker.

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
