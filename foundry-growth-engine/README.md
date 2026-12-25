# FOUNDRY GROWTH ENGINE

> 通称: **仕事してください。**
>
> **仕事してください。公開直前まで、こっちでやっときます。**

## Goal

仕事中に発生した文字・音声・写真・GitHub上の変更などから「何をしたか」を拾い、一般の人にも分かる更新情報へ変換し、必要に応じて個別記事・開発日誌・SNS投稿まで再編する。

公開前には必ずレビューを提示し、人間が **投稿 / 修正 / 記録だけ** を選ぶ。

## Non-goals

- 勝手に公開しない。
- GitHubのコミット文や技術用語をそのまま一般向け更新情報として出さない。
- 個人の書き癖をCoreに焼き込まない。
- 特定CMS・SNS依存の処理をCoreに焼き込まない。
- AIチャット履歴を永続正本にしない。
- 専用入力アプリを標準経路として要求しない。

## Architecture

```text
INPUT
  GitHub changes
  or existing AI / field input
        ↓
[ Input Adapter ]
        ↓
[ fge.work-record/v0 when needed ]
        ↓
┌──────────────────────────┐
│ FOUNDRY GROWTH CORE      │
│                          │
│ normalize                │
│ detect meaningful change │
│ classify                 │
│ rewrite for humans       │
│ score article intent     │
│ build update/article     │
│ build daily journal      │
│ build SNS drafts         │
│ review gate              │
└──────────────────────────┘
       ↙              ↘
[ Knowledge Pack ]   [ Output Adapter ]
                          ↓
              GitHub Pages / CMS / SNS
```

## Work Record / DAY SESSION v1 boundary

GitHubに自然に残る開発作業は、既存のGit inputでそのまま拾う。

Gitに自然には残らない現場作業・写真・音声・AI会話上の作業は、provider-neutralな **Work Record** として耐久保存してからFGEへ渡す。

```text
ChatGPT / Codex / Claude / future AI
          or field capture
                ↓
        fge.work-record/v0
                ↓
      durable Git work ledger
                ↓
               FGE
```

標準のDAY SESSION操作は3つだけ。

```text
「ここまで保存」 → CHECKPOINT / session continues
「これ一本」     → ARTICLE_CHECKPOINT / session continues
「今日は終わり」 → END_DAY / source session sealed
```

詳細: [WORK_RECORD_PROTOCOL.md](WORK_RECORD_PROTOCOL.md)

重要な境界:

```text
AI CHAT != DURABLE MEMORY
SAVE CLAIM != SAVE RECEIPT
SOURCE SEALED != PUBLICATION APPROVED
```

機密性のある生Work Recordはpublic repoへ強制しない。private work ledgerからレビュー済み公開物だけをpublic outputへ出せる構成を標準とする。

## Executable DAY SESSION v1.1

標準経路は専用アプリを要求しない。Gitへ書けるAI/Agentは、同じprovider-neutralなCLIを呼び出す。

```text
human command
  ↓
write-capable AI / agent
  ↓
foundry-growth-engine/scripts/day_session.py
  ↓
fge.work-record/v0
  ↓
existing WorkRecord Input Adapter
  ↓
existing FGE Core
```

Repo-local Codex skill:

```text
.agents/skills/fge-work-session/SKILL.md
```

### 保存前に入力の種類だけ確認する

利用者が明示して、リポジトリのルートから直接実行する例です。架空のデータを使います。引数は端末の履歴に残ることがあるため、秘密情報は渡さないでください。

```sh
python3 -IB foundry-growth-engine/scripts/day_session.py checkpoint --preview \
  --project HIKARI --summary "架空のフレームを確認" --intent RECORD_ONLY
```

`--preview` は `checkpoint`、`article`、`end-day` の入力種別・必須値・メディア指定の整合を確認し、`PREVIEW_ONLY` を返します。Gitや台帳、参照先にアクセスせず、時刻・台帳の状態・保存可否は未確認です。保存、セッションの封印、公開は行いません。`--commit` は併用できません。

### 保存する場合

プレビューは保存の承認には使えません。`--preview` を外すと、`--commit` がなくてもローカルに記録を書き込みます。以下は対象台帳と内容を確認し、その都度ローカルコミットの明示承認を得た場合だけ使います。

```bash
# ここまで保存
python foundry-growth-engine/scripts/day_session.py checkpoint \
  --repo . \
  --project "FOUNDRY GROWTH ENGINE" \
  --summary "ここまでの作業差分" \
  --source-adapter codex \
  --commit

# これ一本
python foundry-growth-engine/scripts/day_session.py article \
  --repo . \
  --project "FOUNDRY GROWTH ENGINE" \
  --summary "記事候補として残す作業差分" \
  --source-adapter codex \
  --commit

# 今日は終わり
python foundry-growth-engine/scripts/day_session.py end-day \
  --repo . \
  --project "FOUNDRY GROWTH ENGINE" \
  --summary "最後の作業差分" \
  --source-adapter codex \
  --commit
```

成功時はSave Receipt JSONを返す。

```text
status = COMMITTED
commit_sha = non-empty
```

この2条件を満たさない限り `保存しました` と扱わない。`LOCAL_ONLY` はローカルファイルが存在するだけで、durable Git saveの完了ではない。

CLIは新しいWork RecordだけをGit commit対象にし、既にstageされている無関係ファイルを巻き込まない。commit失敗時は作成したrecordをrollbackし、偽のSave Receiptを返さない。

`END_DAY` は必要なmediaが `INCOMPLETE` のままではSEALEDを拒否する。SEALED後のsession再開も拒否する。

この実行経路はWork Recordを保存するだけで、公開権限を持たない。公開は従来どおり Review Gate の **投稿 / 修正 / 記録だけ** で決める。

## Core invariants

1. **Core is plain.** User/company-specific knowledge is external.
2. **Knowledge is replaceable.** 担当者交代時はKnowledge Packを交換できる。
3. **Adapters are replaceable.** 接続先変更でCoreを改造しない。
4. **Public release requires human approval.** 自動生成 != 自動公開。
5. **No-change hours do not create noise.** 変更がなければ最終確認時刻のみ更新する。
6. **Raw evidence survives.** UPDATEや日誌を作っても元記録は消さない。
7. **Core changes last.** 新SNS等はまずAdapter/Engine差し替えで吸収し、それでも足りない時のみCoreを変更する。
8. **Chat is temporary.** 永続化できたと言うにはdurable Save Receiptが必要。
9. **Sensitive raw work is not forced public.** source ledgerとpublic outputは分離可能でなければならない。

## Four operator intents

入力時またはレビュー時の人間の意図は最小4系統で扱う。

- **AUTO** — 入力量・密度・新規性・具体性からシステムが判断。
- **RECORD_ONLY** — 記録だけ。公開UPDATE / ARTICLE / JOURNAL候補へ昇格しない。
- **FORCE_ARTICLE** — 情報量が少なくても記事候補へ昇格。
- **REVIEW_DECISION** — 投稿 / 修正 / 記録だけ。

## Article-intent learning

固定文字数だけでは判定しない。

```text
article_intent =
  input_volume
+ deviation_from_personal_baseline
+ density
+ novelty
+ specificity
+ external_value
+ explicit_user_intent
```

ユーザーが記事候補に対して `投稿 / 修正 / 記録だけ` を選んだ履歴をKnowledge側へ反映し、提案精度を改善する。

学習結果はCoreへ混ぜない。

## Knowledge layers

```text
ORGANIZATION
  brand rules / names / prohibited disclosures

PRODUCT
  products / projects / terminology / status

OPERATOR
  writing preference / article threshold / learned decisions

SESSION
  this-time-only instruction
```

すべて着脱可能とし、少なくとも次を提供する。

- CHANGE
- RESET TO PLAIN
- EXPORT
- IMPORT
- ARCHIVE
- CLONE

## Output classes

### UPDATE
短い一次公開記録。一般語で「何が変わったか」を伝える。

例:

> 機能追加｜WebAI Bridgeに購入後のAI設定機能を追加しました。

### ARTICLE / PRESS RELEASE
新製品、新プロジェクト、大きな機能変更など、外部価値が高いものを個別記事化。

### DEVELOPMENT JOURNAL
その日のUPDATE群を材料に再編集した日誌。UPDATE自体は保持する。

### INDEX
過去のUPDATE / ARTICLE / JOURNALを検索できる索引。

主な検索軸:

- free text
- project
- type
- date
- tag

### SNS DRAFT
記事・UPDATEを各SNS向けAdapterで再編した公開前ドラフト。

## Update board behavior

- 1時間に1回データを取得して再編する。
- 意味のある変更があった時だけUPDATEを追加する。
- 変更がなければ `最終確認 HH:MM / 変更なし / 監視継続中` の時刻だけ更新する。
- 技術ログは一般向けの短い分類へ翻訳する。

初期分類:

- 機能追加
- 機能変更
- 機能削除
- 新プロジェクト
- プロジェクト終了
- 新製品
- 製品終了
- 研究・検証
- 方針変更

## GitHub Pages adapter v0

最初のDogfood対象。

予定出力:

```text
/updates/
/articles/
/journal/
/archive/
/data/updates.json
/data/articles.json
/data/journals.json
```

トップには最新更新ボードと最新5日分の日誌タイトルを表示し、それ以前は検索可能なINDEXへ送る。

## Review gate

公開前の最後のUIは極力小さくする。

```text
レビューこれです。投稿しますか？

[ 投稿 ] [ 修正 ] [ 記録だけ ]
```

`投稿` のみOutput Adapterへ公開許可を渡す。

## Safety guard

公開前レビューは仕様上の必須機能。

理由:

- 機密情報
- 個人情報
- 写真への意図しない映り込み
- 誤認識
- 社外秘の数値
- 不適切な自動要約

を人間が最後に止めるため。

## Adapter contract direction

Output Adapterは概ね次の能力で統一する。

```text
preview(content)
publish_update(update)
publish_article(article)
publish_journal(journal)
publish_social(draft)
read_existing_content(query)
```

Input Adapterは概ね次へ正規化する。

```text
source_id
captured_at
actor
text
media[]
source_type
project_hint
explicit_intent
raw_evidence_ref
```

Work Record Input Adapterはこの既存Evidence boundaryへ `fge.work-record/v0` を変換するだけで、provider固有ロジックをCoreへ入れない。

## v0 success criteria

1. GitHub上の実変更を1時間単位で取り込める。
2. 技術コミットを一般向けUPDATEへ変換できる。
3. 無変更時は時刻だけ更新できる。
4. UPDATEから日次JOURNALを生成できる。
5. 最新5日 + 過去INDEXを表示できる。
6. 個別記事候補を作れる。
7. レビューゲートで `投稿 / 修正 / 記録だけ` を選べる。
8. Knowledge Packを外してPlain Coreへ戻せる。
9. GitHub Pages AdapterをCoreから分離できている。
10. 元記録から公開物まで追跡可能である。

## v1 intake success criteria

1. `fge.work-record/v0` をprovider-neutralに読める。
2. `session_sequence` / `content_scope` が曖昧な記録をfail closedできる。
3. `ARTICLE_CHECKPOINT` はDAY SESSIONを閉じずに記事候補へ昇格できる。
4. `END_DAY` 以外がsessionをSEALEDにできない。
5. `RECORD_ONLY` は公開候補へ出ない。
6. Work Recordだけを保存したtransport commitを二重UPDATEとして数えない。
7. media参照はGit外のdurable storeを許容する。
8. 既存FGE Core / hourly cadence / Review Gateを壊さない。

## Product explanation

**仕事してください。公開直前まで、こっちでやっときます。**

仕事中の文字入力・音声・作業記録から「何をしたか」を拾い、必要に応じてホームページの更新情報、個別記事、日誌、SNS投稿へ再編します。公開前にレビューを出すので、投稿 / 修正 / 記録だけを選ぶだけです。
