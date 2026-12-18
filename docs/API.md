# API do MyHome

API JSON do servidor MyHome, usada pela página web e pelo futuro app Android. Todas as respostas são
JSON em UTF-8; datas em ISO 8601 UTC (ex.: `2026-12-17T21:12:03+00:00`).

## Autenticação

| Quem | Como |
|---|---|
| App / integrações | cabeçalho `Authorization: Bearer <chave>` |
| Página web | cookie da sessão; pedidos que alteram algo (POST, PATCH, DELETE) levam também `X-CSRF-Token` |

A chave tem as permissões do usuário dono dela (administrador ou usuário). Erros vêm como
`{"error": "mensagem"}` com o código HTTP: `400` dados inválidos, `401` sem login ou chave inválida,
`403` sem permissão, `404` não encontrado, `429` muitas tentativas erradas (aguarde 5 minutos),
`502` o aparelho ou o broker não recebeu o comando.

### `POST /api/login`

O app entra com usuário e senha e recebe uma chave nova, que guarda no aparelho.

```json
{"username": "ana", "password": "…", "device_name": "Pixel 8"}
```

Resposta: `{"key": "mhk_…", "user": {"id": 1, "username": "ana", "name": "Ana", "is_admin": true}, "version": "1.0.0"}`.
A chave aparece em **Conta › Chaves de API** com o nome `device_name`, onde pode ser revogada.

### `POST /api/logout`

Revoga a chave usada no pedido.

### `GET /api/ping` · `GET /api/me`

`{"ok": true, "version": "1.0.0", "mqtt": true}` e o usuário da chave (`id`, `username`, `name`, `is_admin`).

## Aparelhos

### `GET /api/devices`

```json
{"mqtt": true, "rooms": [{"id": 1, "name": "Sala", "position": 0}], "devices": [ … ]}
```

Cada aparelho:

| Campo | Tipo | Descrição |
|---|---|---|
| `id` | int | identificador no MyHome |
| `topic` | str | tópico MQTT do Tasmota (`http-<ip>` para aparelhos só por HTTP, `thinq-<id>` para LG ThinQ, `st-<id>` para SmartThings) |
| `name` | str | nome dado no MyHome ou, sem ele, o do Tasmota |
| `kind` | str | `light`, `switch`, `shutter`, `sensor` ou `appliance` (LG ThinQ e SmartThings) |
| `room_id`, `room` | int/null, str | cômodo |
| `hidden` | bool | fora da Visão geral |
| `online` | bool | online (LWT do MQTT ou resposta HTTP) |
| `last_seen` | str/null | última mensagem recebida |
| `source` | str | `mqtt`, `http`, `thinq` ou `smartthings` |
| `ip`, `mac`, `model`, `firmware`, `hostname`, `web_url` | str | informações do aparelho |
| `relays` | lista | `{"index": 1, "name": "Abajur", "type": "relay"\|"light"\|"shutter", "state": "ON"\|"OFF"\|null}` (`type` já com a escolha do administrador) |
| `light` | obj/null | `{"caps": ["dimmer","color","ct","white"], "relay": 1, "dimmer": 60, "color": "FF8000", "ct": 300, "hsb": [30,100,60], "white": 0}` |
| `shutters` | obj | `{"1": 50}`: posição (%) de cada persiana |
| `sensors` | lista | `{"key": "AM2301.Temperature", "name": "Temperatura", "unit": "°C", "value": 22.7, "icon": "thermometer", "source": "AM2301"}` |
| `energy` | obj/null | `{"power", "today", "yesterday", "total", "voltage", "current", "factor"}` (W, kWh, V, A) |
| `wifi` | obj/null | `{"rssi": 82, "signal": -59, "ssid": "Casa"}` |
| `uptime` | str | tempo ligado no formato do Tasmota (`2T03:04:05`) |

Aparelhos **LG ThinQ** (`source: "thinq"`) e **SmartThings** (`source: "smartthings"`), com `kind: "appliance"`, usam os
mesmos campos e mais:

| Campo | Tipo | Descrição |
|---|---|---|
| `icon` | str | `air-conditioner`, `washer`, `dryer`, `fridge`, `dishwasher`, `robot-vacuum`, `air-purifier`, `lightbulb`, `television`, `lock`, `door`, `motion`… (ou `appliance`) |
| `type_name` | str | tipo em português (`Ar-condicionado`, `Lavadora`…) |
| `status` | str | resumo para o cartão (`Ligado · Refrigerar · 27,5°C`, `Em funcionamento · 35 min`) |
| `properties` | lista | propriedades do aparelho, lidas do perfil da LG ou das capabilities do SmartThings (abaixo) |

`relays` tem o relé `1` quando o aparelho liga e desliga pela API (ar-condicionado, purificador, luz, tomada…;
`type: "light"` nas luzes do SmartThings): `power`
liga e desliga como num Tasmota, inclusive nos agendamentos. Medidas numéricas só de leitura (temperatura,
tempo restante…) vão para `sensors` e para o histórico. As demais vão para `properties`:

```json
{"id": "airConJobMode.currentJobMode", "name": "Modo", "type": "enum", "writable": true, "unit": "",
 "value": "COOL", "text": "Refrigerar",
 "options": [{"value": "COOL", "label": "Refrigerar"}, {"value": "AIR_DRY", "label": "Desumidificar"}]}
```

`type` é `enum` (com `options`), `boolean`, `range` (com `min`, `max`, `step`), `number`, `string` ou
`duration` (minutos). `text` é o valor pronto para mostrar.

### `GET /api/devices/<id>`

Um aparelho (mesmos campos).

### `PATCH /api/devices/<id>` (administrador)

```json
{"name": "TV", "room_id": 1, "hidden": false, "relay_names": {"1": "TV", "2": "Som"}, "relay_types": {"1": "light", "2": "auto"}}
```

Todos os campos são opcionais; `room_id: null` tira do cômodo. `relay_types` escolhe o tipo de cada relé de um
Tasmota: `light` (luz), `relay` (tomada ou interruptor) ou `auto` (o detectado: `rl` da descoberta, com
`SetOption30 1` contando como luz). Devolve o aparelho.

### Controle

| Pedido | Corpo | Comando Tasmota |
|---|---|---|
| `POST /api/devices/<id>/power` | `{"relay": 1, "state": "ON"\|"OFF"\|"TOGGLE"}` | `POWER<relay> <state>` |
| `POST /api/devices/<id>/light` | `{"dimmer": 0-100, "color": "RRGGBB", "ct": 153-500, "white": 0-100}` (qualquer um) | `Dimmer`, `Color #RRGGBB`, `CT`, `White` |
| `POST /api/devices/<id>/shutter` | `{"index": 1, "position": 0-100}` ou `{"index": 1, "action": "open"\|"close"\|"stop"}` | `ShutterPosition<n>`, `ShutterOpen<n>`… |
| `POST /api/devices/<id>/command` | `{"command": "TelePeriod", "value": "60"}` ou `{"command": "TelePeriod 60"}` | o comando informado |
| `POST /api/devices/<id>/property` | `{"id": "temperature.targetTemperature", "value": 23}` (só LG ThinQ e SmartThings, propriedades com `writable`) | controle pela nuvem da LG ou da Samsung |
| `POST /api/devices/<id>/refresh` | — | pede `Status 0` (MQTT) ou consulta o aparelho (HTTP, LG ou SmartThings) |

A resposta `{"ok": true}` quer dizer que o comando foi enviado; o novo estado chega pelo evento `device`
(ou por `GET /api/devices/<id>`). Em `command`, o **usuário** só pode mandar comandos de controle
(`POWER`, `Dimmer`, `Color`, `HSBColor`, `CT`, `White`, `Fade`, `Speed`, `Scheme`, `Shutter*`); o
**administrador** pode mandar qualquer comando (inclusive `Backlog`). Aparelhos LG e SmartThings só aceitam `POWER`.

Em `property`, o valor é conferido com o perfil do aparelho (opção existente, faixa e passo): valor inválido
devolve `400`; recusa da nuvem (aparelho desligado, controle remoto desativado no aparelho, limite de chamadas)
devolve `502` com o motivo em `error`.

### `GET /api/devices/<id>/history`

Sem parâmetros: as medidas com histórico, `{"keys": [{"key": "ENERGY.Power", "name": "Potência", "unit": "W", "step": false}, …]}`
(`POWER1`, `POWER2`… são os relés, com `step: true`).

Com `?key=ENERGY.Power&hours=24` (1 a 9600 horas):

```json
{"key": "ENERGY.Power", "name": "Potência", "unit": "W", "step": false,
 "points": [["2026-12-17T10:00:00+00:00", 45.0], …]}
```

Até ~1500 pontos (períodos longos são reduzidos). Relés vêm com todos os pontos (1 = ligado, 0 = desligado).

## Cômodos, energia, diário e agendamentos

- `GET /api/rooms` → `{"rooms": [{"id", "name", "position"}]}` (na ordem da Visão geral).
- `GET /api/energy?days=30` → `{"days": ["2026-11-18", …], "devices": [{"id", "name", "room", "online", "energy", "days": [kWh por dia], "total"}], "total": kWh, "power": W}`.
  O consumo do dia é o maior `ENERGY.Today` informado naquele dia (fuso do servidor).
- `GET /api/logbook?limit=100&device_id=1&before=<id>` → `{"entries": [{"id", "at", "device_id", "text"}]}` (mais recentes primeiro; `before` pagina).
- `GET /api/schedules` → `{"schedules": [{"id", "name", "device_id", "device_name", "command", "value", "action", "time", "days", "days_text", "enabled", "last_run"}]}`.
- `POST /api/schedules` (administrador):
  ```json
  {"device_id": 1, "action": "on", "relay": 1, "time": "07:30", "days": [0, 1, 2, 3, 4], "name": "Manhã"}
  ```
  `action`: `on`, `off`, `toggle`, `dimmer`, `ct`, `color` ou `shutter` (com `value`) ou `command`
  (com `command` e `value`). `days`: 0 = segunda … 6 = domingo. Devolve `201` e o agendamento.
- `PATCH /api/schedules/<id>` (administrador): `{"enabled": false}`.
- `DELETE /api/schedules/<id>` (administrador).

## Eventos ao vivo: `GET /api/events`

[Server-Sent Events](https://developer.mozilla.org/docs/Web/API/Server-sent_events). Cada evento tem
`event:` com o tipo e `data:` com JSON:

| Tipo | Dados |
|---|---|
| `hello` | `{"mqtt": true, "version": "1.0.0"}` ao conectar |
| `device` | `{"type": "device", "device": {…}}`: o aparelho completo, a cada mudança |
| `removed` | `{"type": "removed", "id": 3}` |
| `log` | `{"type": "log", "at", "device_id", "text"}`: nova entrada do diário |
| `mqtt` | `{"type": "mqtt", "connected": false}` |
| `raw` | só administradores: resposta bruta de um aparelho (`device_id`, `topic`, `payload`), usada pelo console |

A cada 25 segundos sem eventos chega um comentário (`: ping`). Se a conexão cair, reconecte e recarregue
`GET /api/devices` (eventos perdidos não são reenviados). No Android, use OkHttp com
`okhttp-sse` (ou leitura linha a linha) e o cabeçalho `Authorization`.

## Outros

- `GET /health` (sem login): `{"status": "ok", "mqtt": true}`, usado pelo HEALTHCHECK do Docker.
