# PoE2 Auto-Flask — Lucjedi

Usa os frascos de vida e mana no Path of Exile 2 lendo os orbes da tela.

| Arquivo | Para quê |
|---|---|
| `poe2_autoflask_gui.py` | Versão **Windows** (PoE2 no PC, ou Remote Play no PC) |
| `poe2_autoflask_mac.py` | Versão **Mac** (PS5 pelo chiaki-ng no Mac) |
| `build_exe.bat` | Gera o `.exe` num Windows |
| `build_mac.sh` | Gera o `.app` num Mac |
| `.github/workflows/build.yml` | Gera **os dois** no GitHub, sem precisar de Mac nem Python |

## Gerar pelo GitHub (sem Mac)

1. Crie um repositório no GitHub (pode ser privado) e envie todos os arquivos
   desta pasta, **incluindo a pasta `.github`**.
2. Abra a aba **Actions** do repositório. O build começa sozinho a cada envio
   (ou clique em **Build PoE2 Auto-Flask → Run workflow**).
3. Quando ficar verde, abra a execução e baixe em **Artifacts**:
   - `PoE2AutoFlask-mac` → zip com o `PoE2AutoFlask.app`
   - `PoE2AutoFlask-windows` → o `PoE2AutoFlask.exe`

## Usar no Mac com o PS5

O PS Remote Play oficial só aceita controle físico. Use o **chiaki-ng**
(gratuito, aceita teclado): https://streetpea.github.io/chiaki-ng/

1. **Abrir o app pela primeira vez**: ele não é assinado pela Apple. Clique com
   o botão direito em `PoE2AutoFlask.app` → **Abrir** → **Abrir**. Se o macOS
   bloquear, vá em Ajustes do Sistema → Privacidade e Segurança → **Abrir
   Mesmo Assim**.
2. **Permissões** (o programa avisa e abre os Ajustes): ative o PoE2AutoFlask
   em **Gravação de Tela** e em **Acessibilidade**, depois feche e abra de novo.
3. **Janela**: o padrão procura "chiaki". Use **Escolher...** para pegar outra.
4. **Mapear no chiaki-ng**: nos controles de teclado do chiaki-ng, coloque
   **F13 → D-pad esquerdo** (vida) e **F14 → D-pad direito** (mana). Para o
   chiaki-ng captar a tecla, clique em **Testar tecla da vida** e, durante a
   contagem, clique no campo do mapeamento.
5. Clique em **Ver o que ele lê**: salva `autoflask_captura.png` na Mesa com
   as faixas verdes, que devem cortar o meio dos dois orbes.
6. **Iniciar**. F10 pausa, F12 para (no teclado do Mac pode precisar do `fn`).

Configurações ficam em `~/Library/Application Support/PoE2AutoFlask/`.

> Se você gerar o app de novo, o macOS pode pedir as permissões outra vez.
