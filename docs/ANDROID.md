# App Android

O app Android do MyHome mora neste repositório, como nos outros apps (MyHealth, MySmartPen e Entre Linhas):
projeto Gradle na raiz com o módulo `app/`, ao lado de `server/`. Servidor e app têm a mesma versão (`VERSION`).

## Instalar

Baixe `myhome-vX.Y.Z.apk` do [release](https://github.com/sandinoleao/MyHome/releases) mais recente e abra no
celular (Android 8 ou mais novo). Na primeira vez, informe:

- **Servidor**: o endereço do MyHome na rede de casa, por exemplo `http://192.168.1.3:8099` (Hawky).
- **Usuário** e **senha**: os mesmos da página.

O servidor cria uma chave de API só para o celular. Ela aparece em **Conta › Chaves de API** na página, onde
pode ser revogada; o app volta para a tela de entrada quando a chave deixa de valer.

## Telas

| Aba | O que mostra |
|---|---|
| **Início** | cartões por cômodo (luzes, tomadas, persianas, sensores) e o resumo; toque no ícone liga e desliga |
| **Aparelhos** | lista com busca; toque abre a página do aparelho |
| **Energia** | potência agora, consumo de hoje, consumo por dia e por aparelho |
| **Diário** | eventos agrupados por dia, com os novos chegando ao vivo |
| **Agenda** | agendamentos; o administrador liga, desliga e apaga (criar e editar é pela página) |

A página do aparelho tem relés, brilho, temperatura de cor, branco, cor, persianas, medidas, histórico em
gráfico, informações (IP, MAC, firmware, Wi-Fi) e o diário recente. Com o app aberto, tudo atualiza ao vivo
pelos eventos do servidor (`/api/events`).

## Desenvolvimento

```text
app/src/main/java/br/myhome/app/
├── MyHomeApp.kt          Application: configurações e repositório
├── AppSettings.kt        servidor e chave guardados no aparelho
├── HomeRepository.kt     aparelhos e cômodos, eventos ao vivo e reconexão
├── api/                  cliente HTTP (HttpURLConnection + org.json) e modelos da API
└── ui/                   telas em Jetpack Compose (Material 3, Poppins)
```

```bash
./gradlew testDebugUnitTest assembleDebug
```

O APK de depuração fica em `app/build/outputs/apk/debug/app-debug.apk`.

### Testes com um servidor de verdade

`ServerIntegrationTest` (cliente da API) e `ScreenshotTest` (telas renderizadas com Robolectric, gravadas em
`app/build/screenshots/`) só rodam com um servidor de teste:

```bash
MYHOME_IT_URL=http://127.0.0.1:8080 MYHOME_IT_USER=admin MYHOME_IT_PASSWORD=segredo123 ./gradlew testDebugUnitTest
```

Com o Maven Central limitando downloads, `ROBOLECTRIC_REPO_URL` aponta o Robolectric para um espelho.

## Assinatura

O release usa os mesmos segredos de repositório dos outros apps (Settings › Secrets and variables › Actions):

| Segredo | Conteúdo |
|---|---|
| `ANDROID_KEYSTORE_BASE64` | o arquivo `.jks` em Base64 (`base64 -w0 release.jks`) |
| `ANDROID_KEYSTORE_PASSWORD` | senha do keystore |
| `ANDROID_KEY_ALIAS` | alias da chave |
| `ANDROID_KEY_PASSWORD` | senha da chave |

O workflow grava o keystore e passa o caminho em `ANDROID_KEYSTORE_PATH`; o `app/build.gradle.kts` lê as senhas
das variáveis acima e o `versionName` de `-PversionName` (ou do arquivo `VERSION`). Sem o keystore (build local),
o APK release é assinado com a chave de depuração. Use sempre a mesma chave: o Android só atualiza o app por
cima se a assinatura for igual. O workflow **Build** avisa quando os segredos não estão configurados.

## Ideias para depois

- Widgets e blocos de Configurações Rápidas (Quick Settings) para os aparelhos favoritos.
- Criar e editar agendamentos no app.
