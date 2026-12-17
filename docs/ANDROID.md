# App Android (planejado)

O app Android do MyHome vai morar neste mesmo repositório, como nos outros apps (MyHealth, MySmartPen e
Entre Linhas): projeto Gradle na raiz com o módulo `app/`, ao lado de `server/`.

```text
MyHome/
├── app/                     módulo Android (Kotlin, Jetpack Compose)
├── build.gradle.kts
├── settings.gradle.kts
├── gradle.properties
├── gradle/ e gradlew        Gradle Wrapper
├── server/                  servidor (já existe)
└── VERSION                  versão única do servidor e do app
```

## O que já está pronto

- **API** ([API.md](API.md)): login com usuário e senha (`POST /api/login` devolve uma chave por aparelho),
  lista de aparelhos e cômodos, controle (relés, luz, persianas, comandos), histórico, energia, diário,
  agendamentos e **eventos ao vivo** (`/api/events`) para atualizar a tela sem consultar o servidor.
- **Papéis**: a API já aplica as mesmas regras da página (usuário controla; administrador configura).
- **Workflows**:
  - `build.yml` compila e testa o app (`./gradlew testDebugUnitTest assembleDebug`) assim que `gradlew` e
    `app/` existirem; até lá, o passo é pulado.
  - `release.yml` gera o APK assinado (`./gradlew assembleRelease -PversionName=<VERSION>`) e o anexa ao
    release `vX.Y.Z` como `myhome-vX.Y.Z.apk`, junto da imagem Docker.
- `.gitignore` já ignora os arquivos do Gradle, do Android Studio e chaves (`*.jks`).

## Assinatura

O release usa os mesmos segredos de repositório dos outros apps (Settings › Secrets and variables › Actions):

| Segredo | Conteúdo |
|---|---|
| `ANDROID_KEYSTORE_BASE64` | o arquivo `.jks` em Base64 (`base64 -w0 release.jks`) |
| `ANDROID_KEYSTORE_PASSWORD` | senha do keystore |
| `ANDROID_KEY_ALIAS` | alias da chave |
| `ANDROID_KEY_PASSWORD` | senha da chave |

O `app/build.gradle.kts` deve ler o keystore de `ANDROID_KEYSTORE_PATH` (definido pelo workflow) e as senhas
das variáveis acima, e o `versionName` da propriedade `-PversionName`, como no MyHealth.

## Sugestão de telas (como a página)

- **Entrar**: URL do servidor (ex.: `http://192.168.1.3:8099`), usuário e senha → guarda a chave.
- **Visão geral**: cartões por cômodo, toque no ícone liga/desliga, toque no cartão abre o aparelho.
- **Aparelho**: controles, sensores, gráfico e diário.
- **Energia**, **Diário** e **Agendamentos**.
- Widgets e blocos de Configurações Rápidas (Quick Settings) para os aparelhos favoritos.
