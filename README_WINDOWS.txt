α7V Media Studio — Windows向け .exe ビルドキット
================================================

※ Linux環境からはWindows向けネイティブ .exe を直接クロスコンパイルできないため、
  「Windows PCにPythonを入れずに .exe を入手する方法」と
  「ワンクリックで .exe を作成する方法」の2つを同梱しています。

【方法1：WindowsにPythonを一切入れずに .exe を作る（おすすめ）】
GitHub の無料ビルド機能（GitHub Actions）を使います。

1. このZIPの中身を、ご自身の GitHub リポジトリ（非公開/Private でOK）にアップロードします。
2. リポジトリ上部の「Actions」タブ →「Build Windows EXE」→「Run workflow」をクリックします。
3. 数分待つと完了し、画面下の「Artifacts」から
   `alpha7v-media-studio-windows-exe`（alpha7v-media-studio.exe）をダウンロードできます。
4. ダウンロードした .exe はPython不要でそのままダブルクリック起動できます（OpenCV同梱なので動画サムネイルも単体完結）。

【方法2：Pythonが入ったPCでワンクリック作成する】
1. このZIPを解凍します。
2. `build_windows.bat` をダブルクリックします。
3. 完了すると同じフォルダに `alpha7v-media-studio.exe` が生成されます。
   （生成された .exe だけ他のWindows PCへコピーすれば、Python不要で動作します）

【注意：Windows Defender SmartScreen の警告】
自作の未署名 .exe を初回起動すると「WindowsによってPCが保護されました」と表示されることがあります。
その場合は「詳細情報」→「実行」をクリックして起動してください。
