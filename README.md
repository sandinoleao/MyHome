<p align="center">
  <img src="server/myhome/static/icon.svg" width="96" alt="MyHome" />
</p>

# MyHome

Servidor de automação residencial para aparelhos **Tasmota**: descobre os aparelhos pelo **MQTT**
(o mesmo broker do Home Assistant) ou pela rede (**HTTP**), mostra tudo numa página no estilo do
Home Assistant e guarda histórico, consumo de energia e diário. Roda em **Docker** (contêiner com
SQLite, página web e API) e tem login com vários usuários.

Tem também o **app Android** do MyHome (o APK vem em cada [release](https://github.com/sandinoleao/MyHome/releases)),
que usa a mesma [API](docs/API.md) da página. Veja [docs/ANDROID.md](docs/ANDROID.md).

## O que faz

- **Visão geral**: cartões por cômodo para luzes, tomadas, persianas e sensores (temperatura, umidade,
  potência…). Toque no ícone para ligar/desligar; toque no cartão para abrir o aparelho. Tudo atualiza
  ao vivo, sem recarregar a página.
- **Dispositivos**: lista com estado, IP, modelo, firmware, sinal Wi-Fi e última mensagem. O
  administrador busca aparelhos, adiciona Tasmota sem MQTT pelo IP, ignora ou apaga aparelhos.
- **Página do aparelho**: relés, brilho, temperatura de cor, cor, persianas, sensores, gráfico do
  histórico (24 h, 7 dias, 30 dias, 1 ano), diário, informações e link para a página do Tasmota. Para o
  administrador: nome, cômodo, nomes dos relés, ocultar da Visão geral e **console** de comandos.
- **Energia**: potência atual, consumo de hoje e consumo por dia (7, 30, 90 dias ou 1 ano) das tomadas
  e medidores com Tasmota.
- **Diário**: ligou/desligou (e quem mandou: usuário ou agendamento), online/offline, aparelhos novos.
- **Agendamentos**: ligar, desligar, alternar, brilho, cor, temperatura de cor, posição da persiana ou
  qualquer comando Tasmota num horário, nos dias da semana escolhidos.
- **Eletrodomésticos LG (ThinQ) e Samsung SmartThings**: os aparelhos das duas contas aparecem junto dos
  Tasmota, com controles, histórico, diário e agendamentos (veja abaixo).
- **Modo escuro** automático (segue o sistema) e layout para celular, com instalação como app pelo
  navegador.

## Aparelhos Tasmota

O MyHome conversa com o Tasmota pelos tópicos padrão (`FullTopic` `%prefix%/%topic%/`):

| Tópico | Uso |
|---|---|
| `tasmota/discovery/<MAC>/config` e `/sensors` | descoberta nativa: nome, IP, relés, tipo de luz, sensores |
| `tele/<topic>/LWT` | online / offline |
| `tele/<topic>/STATE` | relés, brilho, cor, Wi-Fi, tempo ligado |
| `tele/<topic>/SENSOR` | sensores e energia (vai para o histórico) |
| `stat/<topic>/RESULT`, `stat/<topic>/POWER<n>`, `stat/<topic>/STATUS*` | respostas aos comandos |
| `cmnd/<topic>/<comando>` | comandos enviados pelo MyHome |

O broker é definido pelo administrador em **Configurações › Broker MQTT**. Para ligar um Tasmota ao mesmo
broker, use o console dele (**Tools › Console**); o comando pronto, com o endereço salvo, aparece em
**Configurações**:

```
Backlog MqttHost 192.168.1.3; MqttPort 1883; SetOption19 0
```

- `SetOption19 0` liga a **descoberta nativa**, usada ao mesmo tempo pelo MyHome e pelo Home Assistant
  (integração Tasmota). Sem ela o MyHome também encontra o aparelho, pelas mensagens `tele`/`stat`.
- Cada aparelho precisa de um `Topic` diferente.
- Para medições mais frequentes (histórico e energia), use `TelePeriod 60` (o padrão é 300 segundos).
- **Luz ou tomada**: o tipo de cada relé vem da descoberta. Lâmpadas, fitas LED e dimmers aparecem como
  luz; relés comuns aparecem como tomada/interruptor, a menos que o Tasmota tenha `SetOption30 1` (a mesma
  opção que o Home Assistant usa para tratar relés como luz). O administrador também pode escolher na
  página do aparelho (**Tipo**: Automático, Luz ou Tomada ou interruptor), por exemplo para um Sonoff Basic
  que acende uma lâmpada comum.
- Aparelhos que só respondem por HTTP: **Dispositivos › Adicionar por IP** (com o usuário e a senha da
  página do Tasmota, se houver). O MyHome consulta `Status 0` a cada 30 segundos.

### Convivência com o Home Assistant

O MyHome e o Home Assistant podem usar o mesmo broker e os mesmos aparelhos ao mesmo tempo: os dois
leem as mesmas mensagens e mandam comandos pelos mesmos tópicos, então um vê o que o outro faz.
A ideia é migrar aos poucos e, no futuro, desligar a integração Tasmota do Home Assistant.

## Eletrodomésticos LG (ThinQ)

O MyHome também lê e controla os aparelhos LG da conta do app **LG ThinQ** (ar-condicionado, lavadora,
secadora, geladeira, lava-louças, purificador, robô aspirador…) pela API oficial da LG (ThinQ Connect):

1. Em [connect-pat.lgthinq.com](https://connect-pat.lgthinq.com), entre com a conta do app LG ThinQ, clique
   em **Add new token**, marque todas as permissões e copie o token.
2. No MyHome, em **Configurações › LG ThinQ**, cole o token, confira o país (`BR`) e salve.

Os aparelhos aparecem em **Dispositivos** e na **Visão geral** com um resumo (ex.: `Em funcionamento · 35 min`).
O MyHome lê o "perfil" de cada aparelho e monta as medidas e os controles a partir dele: liga/desliga (que
também funciona nos agendamentos), modos, temperatura desejada, ventilação etc. Temperaturas e tempos vão para
o histórico, e mudanças de estado (ligou, terminou, porta aberta) vão para o diário. O estado é lido da nuvem
da LG a cada 2 minutos e logo depois de cada comando. Alguns aparelhos (como lavadoras) só aceitam comandos
com o **controle remoto** ativado no próprio aparelho.

## Samsung SmartThings

O MyHome também lê e controla os aparelhos da conta **SmartThings**: eletrodomésticos e TVs Samsung e os
aparelhos de outras marcas ligados a um hub SmartThings (Zigbee, Z-Wave, Matter): luzes, tomadas, sensores de
porta, movimento, temperatura e vazamento, fechaduras, persianas, ar-condicionado, geladeira, lavadora…

Os tokens pessoais do SmartThings valem só 24 horas, então o acesso é por **OAuth**: você cria uma vez um
"app" na sua conta e o MyHome renova o acesso sozinho.

1. Instale o [SmartThings CLI](https://github.com/SmartThingsCommunity/smartthings-cli/releases) (ou
   `npm install -g @smartthings/cli`).
2. No MyHome, abra **Configurações › Samsung SmartThings** e copie o **Endereço de retorno** (algo como
   `http://192.168.1.10:8080/configuracoes/smartthings/retorno`).
3. Rode `smartthings apps:create` (o CLI abre o login da Samsung no navegador) e responda:
   - tipo: **OAuth-In App**; nome: `MyHome` (descrição, ícone e Target URL podem ficar em branco);
   - escopos: marque **`r:devices:*`** e **`x:devices:*`**;
   - Redirect URI: cole o endereço de retorno do passo 2.
4. O CLI mostra o **OAuth Client Id** e o **OAuth Client Secret** (o secret aparece uma vez só: guarde).
5. No MyHome, cole os dois, clique em **Salvar e entrar com a Samsung**, entre com a conta do SmartThings
   e autorize. Você volta para o MyHome com os aparelhos encontrados.

Se a Samsung não aceitar o endereço `http://` do MyHome como Redirect URI, use `https://httpbin.org/get` no
CLI e no campo **Endereço de retorno** do MyHome; depois de autorizar, copie o endereço final da página
(com `?code=…&state=…`) e cole em **Não voltou sozinho?**.

O MyHome mostra cada aparelho com um resumo (`Acesa · 60%`, `Fechado · 24,5°C`, `Em funcionamento · 35 min`)
e monta os controles a partir das capabilities: liga/desliga (também nos agendamentos), brilho,
temperatura de cor, modo e temperatura do ar-condicionado, temperatura da geladeira, fechadura, persiana,
volume e entrada da TV… Temperaturas, umidade, potência, energia e bateria vão para o histórico; porta,
presença, vazamento, fumaça, fechadura e mudança de estado vão para o diário. O estado é lido da nuvem da
Samsung a cada 90 segundos e logo depois de cada comando. Se o MyHome ficar mais de 30 dias sem renovar o
acesso, basta entrar com a Samsung de novo.

## Servidor (Docker)

```bash
docker run -d --name myhome --restart unless-stopped -p 8080:8080 \
  -e MYHOME_USER=admin -e MYHOME_PASSWORD='troque-esta-senha' \
  -v myhome-data:/data ghcr.io/sandinoleao/myhome:latest
```

Ou `docker compose up -d` com o [`server/docker-compose.yml`](server/docker-compose.yml)
(troque `image:` por `build: .` para compilar localmente). No Hawky, o MyHome é instalado pelo
`hawky-install` (`containers/myhome-install.sh`, porta **8099**).

| Variável | Padrão | Uso |
|---|---|---|
| `MYHOME_MQTT_CLIENT_ID` | `myhome` | identificação no broker |
| `MYHOME_DISCOVERY_PREFIX` | `tasmota/discovery` | prefixo da descoberta nativa do Tasmota |
| `MYHOME_GROUP_TOPIC` | `tasmotas` | tópico de grupo usado em **Buscar** |
| `MYHOME_HISTORY_DAYS` | `365` | dias de histórico e diário guardados |
| `MYHOME_USER` | `admin` | administrador criado na primeira execução |
| `MYHOME_PASSWORD` | gerada e mostrada no log | senha inicial (depois, troque em **Conta**) |
| `TZ` | `America/Sao_Paulo` | fuso das datas e dos agendamentos |
| `PORT` | `8080` | porta HTTP |

O **broker MQTT** (endereço, porta, usuário e senha) não vai no contêiner: depois do primeiro login, o
administrador informa em **Configurações › Broker MQTT**. O MyHome guarda no banco e se reconecta na hora
ao salvar, sem reiniciar. Sem broker, só os aparelhos HTTP funcionam.

Mantenha o volume `/data`: sem ele, aparelhos, histórico, usuários e o broker somem ao recriar o contêiner.
Sem `MYHOME_PASSWORD`, a senha do primeiro administrador aparece no log:

```bash
docker logs myhome 2>&1 | grep "Usuário criado"
```

Para acesso fora de casa, use um proxy reverso com HTTPS (ou a VPN).

### Usuários

- O primeiro usuário é **administrador**. Em **Usuários**, ele cria contas, redefine senhas, concede ou
  retira o papel de administrador e apaga usuários.
- **Administrador**: tudo, inclusive aparelhos (nome, cômodo, ocultar, ignorar, apagar, adicionar por IP),
  cômodos, agendamentos, usuários e o **console** de comandos Tasmota.
- **Usuário**: vê e controla os aparelhos (ligar/desligar, brilho, cor, temperatura de cor, persianas), a
  energia, o diário e os agendamentos (sem alterar).
- Cada usuário gerencia o próprio perfil, a própria senha e as próprias **chaves de API** em **Conta**.

## Desenvolvimento

```bash
cd server
pip install -r requirements.txt pytest
python -m pytest -q tests
MYHOME_DB=./dev.db MYHOME_PASSWORD=segredo123 python -m myhome   # broker em Configurações
```

Estrutura:

```text
MyHome/
├── VERSION                  versão do release (servidor e app)
├── CHANGELOG.md             notas de cada versão (usadas no release)
├── docs/
│   ├── API.md               API JSON e eventos ao vivo (página e app Android)
│   └── ANDROID.md           app Android: instalação, desenvolvimento e assinatura
├── server/                  servidor (Python: Flask, waitress, paho-mqtt, SQLite)
│   ├── Dockerfile
│   ├── docker-compose.yml
│   ├── myhome/
│   │   ├── app.py           páginas, login, papéis e API
│   │   ├── hub.py           MQTT, estado dos aparelhos, HTTP, histórico, diário, eventos
│   │   ├── tasmota.py       interpretação das mensagens e validação de comandos
│   │   ├── cloud.py         partes comuns dos aparelhos de nuvem (validação e textos)
│   │   ├── smartthings.py   SmartThings: API oficial, OAuth e leitura das capabilities
│   │   ├── thinq.py         LG ThinQ: API oficial e leitura dos perfis dos aparelhos
│   │   ├── scheduler.py     agendamentos
│   │   ├── db.py            banco SQLite
│   │   ├── templates/       páginas (Jinja)
│   │   └── static/          CSS, JavaScript e ícone
│   └── tests/
├── app/                     app Android (Kotlin, Jetpack Compose)
├── build.gradle.kts, settings.gradle.kts, gradle/, gradlew
└── .github/workflows/
    ├── build.yml            testes, imagem Docker de teste e APK de depuração
    └── release.yml          release, imagem ghcr.io e APK assinado
```

## Releases

1. Atualize `VERSION`, `VERSION` em `server/myhome/app.py` e adicione a seção `## [X.Y.Z]` ao `CHANGELOG.md`.
2. Envie ao `main`. O workflow **Release** publica o release `vX.Y.Z` com as notas do CHANGELOG, o APK
   assinado `myhome-vX.Y.Z.apk` e a imagem `ghcr.io/sandinoleao/myhome:X.Y.Z` e `:latest`.
3. No Hawky: `cont-update myhome` (recria o contêiner com a imagem nova; os dados ficam).
