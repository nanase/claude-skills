---
description: 日本語を書く直前に、書くものに合うスキルを選ぶ対応表である。PR・コミット・文書・UI の文言・デザイン案・解説・議事録・メールなど、日本語を書く前に使う。
name: japanese-routing
---

# japanese-routing — 書くものに合う日本語のスキルを選ぶ

日本語を書く直前にこの表を読み、選んだスキルを Skill ツールで読む。会話の初めに読んでいても、長い作業のあとなら読み直す。

| 書くもの | スキル |
| --- | --- |
| PR の本文 | `readable:readable-japanese` と `readable:readable-docs` で書き、出す前に `yomiyasu:yomiyasu` で推敲する |
| PR と Issue のタイトル、Issue の本文、コミットの件名と本文、コードのコメント、Markdown の文書 | `readable:readable-japanese` と `readable:readable-docs` |
| 画面に出す UI の文言 | `readable:readable-japanese` |
| デザイン案のアーティファクト（案の説明と、案に載せる画面の文言） | 画面の文言は `readable:readable-japanese` で書き、案の説明は公開するたびに `yomiyasu:yomiyasu` で推敲する |
| 解説・記事の推敲 | `yomiyasu:yomiyasu` |
| 議事録・企画書・報告書・スライドの構成 | `natural-japanese:natural-japanese` |
| 提案書・企画書の論旨の検査 | `natural-japanese:critical-thinking` |
| メール・チャット・お知らせ | `nihongo` |

## 表のスキルが入っていないとき

`readable` 以外は外部のスキルで、入っていない環境がある。

- 入っていなければ `readable:readable-japanese` で代える
- `yomiyasu` は、名前を出して頼まれたときだけ動く。この表が名前を出しているので、推敲の段で呼んでよい

## ほかの規則と食い違うとき

常に読み込まれる日本語の規則（CLAUDE.md から読む規則など）とこの表が食い違うときは、この表に従う。
