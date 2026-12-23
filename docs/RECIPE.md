# Arcana Recipe Format

> Maintained By: [Arcana Land](https://github.com/arcanaland)
>
> Version: format 1 (draft)

## Table of Contents

- [1. Introduction](#1-introduction)
  - [1.1 Scope and Design Goals](#11-scope-and-design-goals)
  - [1.2 Document Conventions](#12-document-conventions)
  - [1.3 Terminology](#13-terminology)
  - [1.4 Versioning and Compatibility](#14-versioning-and-compatibility)
  - [1.5 References](#15-references)
- [2. The Recipe Directory](#2-the-recipe-directory)
  - [2.1 Layout](#21-layout)
  - [2.2 File Format and Encoding](#22-file-format-and-encoding)
  - [2.3 Included Paths](#23-included-paths)
  - [2.4 What a Recipe Holds](#24-what-a-recipe-holds)
- [3. The Header](#3-the-header)
  - [3.1 `format`](#31-format)
  - [3.2 `[recipe]`](#32-recipe)
  - [3.3 `[output]`](#33-output)
  - [3.4 `[requires]`](#34-requires)
- [4. Inputs](#4-inputs)
  - [4.1 Common Keys](#41-common-keys)
  - [4.2 `fetched`](#42-fetched)
  - [4.3 `build-local`](#43-build-local)
  - [4.4 `vendored`](#44-vendored)
- [5. The Build Method](#5-the-build-method)
  - [5.1 `assemble-pack/1`](#51-assemble-pack1)
    - [5.1.1 `[[build.text]]`](#511-buildtext)
  - [5.2 `assemble-deck/1`](#52-assemble-deck1)
    - [5.2.1 `[build.deck]`](#521-builddeck)
    - [5.2.2 `[[build.images]]`](#522-buildimages)
- [6. Expectations](#6-expectations)
- [7. The Escape Hatch](#7-the-escape-hatch)
- [8. The Vocabulary](#8-the-vocabulary)
  - [8.1 Extractors](#81-extractors)
  - [8.2 Normalizations](#82-normalizations)
  - [8.3 Bindings](#83-bindings)
  - [8.4 Parsers](#84-parsers)
  - [8.5 Deck Content](#85-deck-content)
- [9. Included Files](#9-included-files)
  - [9.1 `spans.toml`](#91-spanstoml)
  - [9.2 `drops.toml`](#92-dropstoml)
  - [9.3 `cards.toml`](#93-cardstoml)
- [10. The Recipe Package](#10-the-recipe-package)
- [11. Building](#11-building)
- [12. Linting (Informative)](#12-linting-informative)
- [Appendix A: Open Questions](#appendix-a-open-questions)
- [Appendix B: Examples](#appendix-b-examples)

## 1. Introduction

### 1.1 Scope and Design Goals

An *arcana recipe* is a set of instructions that builds an Arcana Land artifact (e.g., a [tarot deck](https://github.com/arcanaland/specifications/blob/main/DECK.md) or [esoterica pack](https://github.com/arcanaland/specifications/blob/main/ESOTERICA.md) from source files. A recipe does not contain media from the work it builds.

The format is designed for:

- Byte-identical output through version pins of sources along with hashes of the canonical form of the source.
- Describing sources that can either be fetched externally or bundled with the recipe, if licensing terms allow.
- Simple cataloging for Arcana Land and byte-reproducible zip ([§10](#10-the-recipe-package)).

### 1.2 Document Conventions

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY" and "OPTIONAL" in this document are to be interpreted as described in BCP 14 ([RFC 2119](https://www.rfc-editor.org/rfc/rfc2119), [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174)) when, and only when, they appear in all capitals.

Sections titled (Informative) contain no requirements, and all Notes and Examples are informative. Everything else is normative. Where an example appears to conflict with a rule, the rule governs.

This document addresses three actors. **Authors** write recipes. **Builders** read a recipe and produce its package. **Linters** check a recipe before it is published. lxx is a builder and a linter.

### 1.3 Terminology

| Term               | Meaning                                                                                                          |
| ------------------ | ---------------------------------------------------------------------------------------------------------------- |
| **canonical text** | The extracted and normalized text of an input. ([§5.1.1](#511-buildtext)).                                       |
| **content**        | What a build method promises to reproduce such as a pack's bytes or a deck's pixels ([§5](#5-the-build-method)). |
| **exact recipe**   | A recipe whose every pin is exact, so its content is fully determined by its inputs ([§4](#4-inputs)).           |
| **hatch**          | A shell command via `untrusted_build_command` used in place of a vocabulary term ([§7](#7-the-escape-hatch)).    |
| **image input**    | An image set that a `[[build.images]]` method uses ([§4](#4-inputs)).                                            |
| **include**        | A file in the recipe directory ([§2.3](#23-included-paths)).                                                     |
| **pin**            | The hash a recipe records of an input's content as its reader reads it, under a term ([§4](#4-inputs)).          |
| **term**           | A name from the vocabulary `name/N` (e.g., `spans/1`) ([§8](#8-the-vocabulary)).                                 |
| **text input**     | An input that a `[[build.text]]` method uses ([§4](#4-inputs)).                                                  |

### 1.4 Versioning and Compatibility

The format and the vocabulary are versioned separately.

**`format`** ([§3.1](#31-format)) is an integer that changes only when an existing key's meaning changes or a key is removed. Adding a key, a table or a term doesn't change it. Every table refuses unknown keys, so a builder that predates a key refuses a recipe that uses it, and the recipe's `[requires].lxx` ([§3.4](#34-requires)) says which builder it needs.

Terms have a version suffix `name/N`. A term version, once shipped, MUST NOT be removed and MUST NOT change its output. A change that could alter one byte of a build's content ([§5](#5-the-build-method)) ships as `name/N+1` alongside the old version. A recipe written against `spans/1` keeps building the same content on every later lxx.

Keys that produce no bytes themselves aren't versioned: `[[input]].kind`, the normalizations (a closed set, [§8.2](#82-normalizations)) and the card transforms.

### 1.5 References

| Reference                    | Title                                                                                                  | Where used                                     |
| ---------------------------- | ------------------------------------------------------------------------------------------------------ | ---------------------------------------------- |
| **BCP 14**                   | [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119), [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174) | [§1.2](#12-document-conventions)               |
| **TOML 1.0.0**               | [toml.io/en/v1.0.0](https://toml.io/en/v1.0.0)                                                         | [§2.2](#22-file-format-and-encoding)           |
| **Tarot Deck Specification** | [DECK.md](https://github.com/arcanaland/specifications/blob/main/DECK.md)                              | [§3.3](#33-output), [§5.2](#52-assemble-deck1) |
| **Esoterica Specification**  | [ESOTERICA.md](https://github.com/arcanaland/specifications/blob/main/ESOTERICA.md)                    | [§3.3](#33-output), [§5.1](#51-assemble-pack1) |
| **PEP 440**                  | [Version specifiers](https://packaging.python.org/en/latest/specifications/version-specifiers/)        | [§3.4](#34-requires)                           |
| **Unicode Normalization**    | [UAX #15](https://unicode.org/reports/tr15/)                                                           | [§8.2](#82-normalizations)                     |
| **APPNOTE**                  | [.ZIP File Format Specification](https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT)          | [§10](#10-the-recipe-package)                  |
| **deckle** (informative)     | The deck builder, [arcanaland/deckle](https://github.com/arcanaland/deckle)                            | [§5.2](#52-assemble-deck1)                     |

## 2. The Recipe Directory

### 2.1 Layout

A recipe is a directory with a file named `arcana-build.toml` at its root. Other files in the directory are included by relative path from `arcana-build.toml`.

```text
example-tarot-meanings/
├── arcana-build.toml
├── spans.toml        # [[build.text]].spans
└── drops.toml        # [[build.text]].drops
```

A recipe directory MUST NOT contain a symbolic link. Every entry under it is a regular file or a directory.

Two kinds of path are outside the recipe: any path with a component that starts with `.` (such as `.git/` or `.editorconfig`), and `dist` at the recipe's root with everything under it, which is where a builder puts what it builds. Builders, linters and the package rule ([§10](#10-the-recipe-package)) ignore these paths and an include MUST NOT name one.

### 2.2 File Format and Encoding

The `arcana-build.toml` manifest and every included `.toml` file MUST be valid TOML 1.0.0 encoded as UTF-8.

Every table this document defines is closed. A builder MUST refuse a key it doesn't define, except in `[build.meta]` ([§5.1](#51-assemble-pack1)) and `[expect]` ([§6](#6-expectations)), which are open by design.

Values have the TOML type given for them. A builder MUST NOT coerce between types: the string `"1"` is not the integer `1`. An integer is accepted where a float is given.

A sha256 value is 64 lowercase hexadecimal characters. A size is a non-negative integer count of bytes.

### 2.3 Included Paths

Every key that names a file in the recipe (e.g., `[[input]].path`, `[build.deck].files`) takes an *included path*, which:

- MUST be relative and use `/` as its separator. It MUST NOT start with `/` or contain `\`.
- MUST NOT contain a `..` component or any component that starts with `.`, and MUST NOT start with a `dist` component.
- MUST name an existing regular file inside the recipe directory and MUST NOT pass through a symbolic link.

### 2.4 What a Recipe Holds

A recipe MUST NOT contain the text of the work it builds, its images, or either of them encoded in any form. Every file in the recipe directory MUST be UTF-8 text.

> [[NOTE]]
> A linter can only approximate this rule. [§12](#12-linting-informative) lists the checks lxx runs. A recipe built only from `fetched` open works may still quote short names and titles from them in its included files, such as a deck's card names.

## 3. The Header

The header is common to every recipe.

### 3.1 `format`

`format` is a REQUIRED top-level integer. This document defines format `1`.

A builder MUST read `format` before validating any other key, and MUST refuse a recipe whose `format` is missing, isn't an integer or isn't supported.

### 3.2 `[recipe]`

The recipe's own identity. REQUIRED.

| Key          | Type        | Required | Meaning                                                                                                                         |
| ------------ | ----------- | -------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `identifier` | string      | yes      | `<realm>/recipe/<kind>-<slug>`, where `<kind>` is `[output].kind` ([§3.3](#33-output)). The realm contains no `/` or whitespace |
| `release`    | integer ≥ 1 | yes      | The recipe's own revision. It increases when the recipe changes but its output's version doesn't                                |
| `summary`    | string      | yes      | A non-empty, one-line description                                                                                               |

### 3.3 `[output]`

The package the recipe builds. REQUIRED. A recipe builds exactly one package.

| Key          | Type   | Required | Meaning                                                                             |
| ------------ | ------ | -------- | ----------------------------------------------------------------------------------- |
| `kind`       | string | yes      | `"esoterica"` or `"deck"`                                                           |
| `identifier` | string | yes      | The package's identifier. Its last segment names the files a build writes           |
| `version`    | string | yes      | The package's own version. A non-empty, one-line, free-form string with no ordering |

The identifier's **last segment** is what follows its last `/`, or all of it if it has none. It MUST match `[A-Za-z0-9][A-Za-z0-9._-]*`, so it's safe as a file name.

### 3.4 `[requires]`

| Key   | Type   | Required | Meaning                                                                                   |
| ----- | ------ | -------- | ----------------------------------------------------------------------------------------- |
| `lxx` | string | yes      | A PEP 440 version specifier (e.g., `">=0.4"`) for the lxx versions that build this recipe |

`[requires]` is REQUIRED. Because every table is closed ([§2.2](#22-file-format-and-encoding)), `[requires].lxx` is how a recipe declares a key or term added after format 1 was first published.

## 4. Inputs

`[[input]]` is an array of tables with at least one entry. Each entry is something the build reads. Its `kind` says where it comes from ([§4.2](#42-fetched)–[§4.4](#44-vendored)). The specific build methods define the kinds of inputs ([§5](#5-the-build-method)).

| Method                    | `fetched`                   | `build-local`                           | `vendored`                  |
| ------------------------- | --------------------------- | --------------------------------------- | --------------------------- |
| text                      | one file (verified by hash) | one file (matched by canonical text)    | rejected                    |
| image                     | one zip (verified by hash)  | one image per card (matched by binding) | rejected                    |
| `untrusted_build_command` | one file (verified by hash) | one file (verified by hash)             | one file (verified by hash) |

**Pins.** A recipe pins the contents for the inputs. A text's pin is its extractor and normalizations with the canonical text's `sha256` and `lines` ([§5.1.1](#511-buildtext)). An image set's pin is its binding with each entry's hash ([§8.3](#83-bindings), [§9.3](#93-cardstoml)). A pin is **exact** if two inputs with the same pinned hash always give the build the same content, and a recipe is exact only if all of its pins are.

### 4.1 Common Keys

| Key    | Type   | Required | Meaning                                                     |
| ------ | ------ | -------- | ----------------------------------------------------------- |
| `name` | string | yes      | Matches `[a-z][a-z0-9-]*`. Unique among the recipe's inputs |
| `kind` | string | yes      | `"fetched"`, `"build-local"` or `"vendored"`                |

An input's keys say where it comes from and how it is checked, never what it is. That is declared by the method that names it ([§5](#5-the-build-method)).

A builder MUST check each input before anything reads it: a `fetched` or `vendored` input by its file's hash, and a `build-local` input by its pin ([§4.3](#43-build-local)).

### 4.2 `fetched`

A file the builder downloads.

| Key      | Type             | Required | Meaning                                                                              |
| -------- | ---------------- | -------- | ------------------------------------------------------------------------------------ |
| `url`    | array of strings | yes      | At least one URL, each starting with `https://`. Mirrors of one file, tried in order |
| `sha256` | sha256           | yes      | The file's hash                                                                      |
| `size`   | size             | yes      | The file's size                                                                      |

Because the hash names the file, a builder MAY cache fetched files by sha256 and MAY try the URLs in any order. Listing an author's URL after a mirror is how a recipe keeps both provenance and a fallback.

### 4.3 `build-local`

Something the builder itself should provide, such as a work they own. Its identity is its pin ([§4](#4-inputs)), not its file's bytes. A build-local input that no method reads has no pin, and is identified by the hashes in `accepted`.

| Key                 | Type            | Required    | Meaning                                                                          |
| ------------------- | --------------- | ----------- | -------------------------------------------------------------------------------- |
| `label`             | string          | yes         | What the builder must own, such as an edition or release. Non-empty. Informative |
| `accepted`          | array of tables | see below   | Files known to hold the input. Each entry has the keys below                     |
| `accepted[].sha256` | sha256          | yes         |                                                                                  |
| `accepted[].size`   | size            | yes         |                                                                                  |
| `accepted[].format` | string          | yes         | The file's format. Non-empty. Informative                                        |
| `accepted[].label`  | string          | no          | Which release of the file this is, where `label` covers several. Non-empty       |

`accepted` has at least one entry, except on an image input, where a builder MUST refuse it.

lxx looks for build-local files under its input directory, given by `lxx build --input-dir DIR` or else by `$LXX_INPUT_DIR`, or under the path given for one input with `--input NAME=PATH`. A builder MUST NOT open an archive to find a build-local file. A builder MUST NOT record a path or a file name for a build-local file in anything it writes.

**A text input or an unread input** is one file. A builder finds it among the files it was given by a hash in `accepted`. For a text input, the builder checks it by its canonical text ([§5.1.1](#511-buildtext)), and each `accepted` entry MUST yield the same canonical text. A builder MAY accept a file given by path that isn't in `accepted` if it yields the canonical text, and records in the build's provenance that the file wasn't listed. An unread input is checked by the hashes in `accepted` alone.

**An image input** is one image per entry in its image set's card list ([§9.3](#93-cardstoml)). A builder finds each entry among the image files it was given, and checks it by its image set's binding ([§8.3](#83-bindings)). Under an exact binding such as `lxx-pixels/1`, that's a lookup by hash and a recomputation of it. Other images there are ignored. An entry that can't be found fails the build, and the builder's message names the entry by its kind and key, such as `card major_arcana.00`, not by a file path. A builder MUST NOT record a file hash for any image it found. The build's provenance lists the entries' pixel hashes.

A builder MUST refuse an input that is both a text input and an image input, and a `url` key on any build-local input, suggesting the recipe use a fetched input instead.

### 4.4 `vendored`

A file shipped inside the recipe.

| Key      | Type          | Required | Meaning                             |
| -------- | ------------- | -------- | ----------------------------------- |
| `path`   | included path | yes      | Where it is in the recipe directory |
| `sha256` | sha256        | yes      | Its hash                            |

A vendored file is UTF-8 that does not contain any text from the built artifact. Only a hatch reads one: a builder MUST refuse a `[[build.text]]` or a `[[build.images]]` that reads a vendored input, since a recipe holds none of the work it builds ([§2](#2-the-recipe-directory)).

## 5. The Build Method

The `[build]` table is REQUIRED. It has exactly one of these two keys:

| Key                       | Type             | Meaning                                                                                                            |
| ------------------------- | ---------------- | ------------------------------------------------------------------------------------------------------------------ |
| `method`                  | term             | The build method: `assemble-pack/1` ([§5.1](#51-assemble-pack1)) or `assemble-deck/1` ([§5.2](#52-assemble-deck1)) |
| `untrusted_build_command` | array of strings | A build hatch in place of a method ([§7](#7-the-escape-hatch))                                                     |

Parameters a method reads are declared in subtables of `[build]` that the method defines. A builder MUST refuse a subtable of `[build]` that the method doesn't define. A hatch does not have a subtable.

| Method            | Builds `[output].kind` | Reads                                                                                                                    |
| ----------------- | ---------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| `assemble-pack/1` | `"esoterica"`          | `[build.meta]`, and one or more texts in `[[build.text]]` ([§5.1.1](#511-buildtext))                                     |
| `assemble-deck/1` | `"deck"`               | `[build.deck]` ([§5.2.1](#521-builddeck)), and one or more image sets in `[[build.images]]` ([§5.2.2](#522-buildimages)) |

Each method defines its output's content.

A method reads an input by naming it. Each `input` key in `[[build.text]]` and `[[build.images]]` MUST name an `[[input]]` of the recipe, and no input may be named twice.

### 5.1 `assemble-pack/1`

Builds an esoterica pack from one or more texts.

| Table            | Required          | Meaning                                                                                                  |
| ---------------- | ----------------- | -------------------------------------------------------------------------------------------------------- |
| `[build.meta]`   | no                | The pack's `[meta]` and the order of its entries. **Pending** ([Appendix A](#appendix-a-open-questions)) |
| `[[build.text]]` | yes, at least one | The texts the pack is built from ([§5.1.1](#511-buildtext))                                              |

```toml
[build]
method = "assemble-pack/1"

[build.meta]
schema_version = "1.0"
name = "Example Tarot Meanings"

[[build.text]]
input = "book"
extract = "plain/1"
normalize = ["nfc", "lf", "rstrip", "squeeze-blank", "trim"]
sha256 = "2222222222222222222222222222222222222222222222222222222222222222"
lines = 120
coverage = "full"
parser = "spans/1"
spans = "spans.toml"
drops = "drops.toml"
```

The method runs in these stages in order:

1. **Parse.** Each text's `parser` reads its canonical text, in the order the texts are listed. Each span it reads either gives a value to a target and key (content) or consumes lines as structure.
2. **Coverage.** In a text whose `coverage` is `"full"`, every line that isn't blank MUST be read by exactly one span or dropped by the text's `drops` file ([§9.2](#92-dropstoml)). A line that is neither, or both, fails the build. A text whose `coverage` is `"partial"` isn't checked. Blank lines are never checked, and a span or a drop may include them.
3. **Assemble.** The content values become a single esoterica document. Two content spans, in the same text or in different ones, MUST NOT write the same target and key.
4. **Check.** The document MUST be valid under the Esoterica Specification and the counts in `[expect]` ([§6](#6-expectations)) MUST match it.
5. **Write.** The document is serialized as TOML.

**The content.** An esoterica pack's content is its package file's bytes, which `[expect].sha256` checks.

**Pending.** The document's key order and its TOML serialization ([Appendix A](#appendix-a-open-questions)).

#### 5.1.1 `[[build.text]]`

One text: the input it comes from, how it's extracted, the canonical text that results, and the files that address that text by line.

| Key         | Type             | Required | Meaning                                                                                                                                             |
| ----------- | ---------------- | -------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| `input`     | string           | yes      | The `name` of the `[[input]]` it reads                                                                                                              |
| `extract`   | term, or table   | yes      | How the file becomes text: an extractor ([§8.1](#81-extractors)), or a table whose one key is `untrusted_build_command` ([§7](#7-the-escape-hatch)) |
| `normalize` | array of strings | yes      | Normalizations applied in order ([§8.2](#82-normalizations)). It MAY be empty                                                                       |
| `sha256`    | sha256           | yes      | sha256 over the canonical text's UTF-8 bytes                                                                                                        |
| `lines`     | integer ≥ 0      | yes      | The number of LF characters in the canonical text                                                                                                   |
| `parser`    | term             | yes      | Reads the canonical text's structure ([§8.4](#84-parsers))                                                                                          |
| `spans`     | included path    | yes      | The parser's span file for this text ([§9.1](#91-spanstoml))                                                                                        |
| `coverage`  | string           | yes      | `"full"` if the pack accounts for every line of this text that isn't blank, `"partial"` if it uses only some of them                                |
| `drops`     | included path    | no       | Lines of this text the build consumes without output ([§9.2](#92-dropstoml)). Only when `coverage` is `"full"`                                      |

The **canonical text** is the extractor's output with the normalizations applied in the order listed. A builder MUST fail when its sha256 or its line count differs from `sha256` and `lines`, and MUST NOT go on with a text that fails.

The canonical text's **lines** are its contents split on LF, without a final empty element after a trailing LF. Lines are numbered from 1. They are the positions this text's `spans` and `drops` files refer to, and those files refer to no other text.

A line is **blank** if every character in it is whitespace, or it has none. A character is **whitespace** if its Unicode general category is `Zs` or its bidirectional class is `WS`, `B` or `S`. Everything in this document that tests for whitespace or blank lines uses these definitions.

`coverage` is a claim the recipe makes about its pack, and a builder records it in the build's provenance ([§11](#11-building)). It changes no bytes of the pack. A builder MUST refuse `drops` on a text whose `coverage` is `"partial"`, since nothing would check it.

### 5.2 `assemble-deck/1`

Builds a deck conforming to the Tarot Deck Specification from the images its image sets bind: cards and card backs. Each is found by its binding, rotated, cropped and, where the card list asks, masked to rounded corners, then written into a conformant deck package at each of the deck's heights.

| Table              | Required          | Meaning                                                                                                   |
| ------------------ | ----------------- | --------------------------------------------------------------------------------------------------------- |
| `[build.deck]`     | yes               | The deck's manifest, its other files and the heights its images are written at ([§5.2.1](#521-builddeck)) |
| `[[build.images]]` | yes, at least one | The image sets the cards come from ([§5.2.2](#522-buildimages))                                           |

```toml
[build]
method = "assemble-deck/1"

[build.deck]
manifest = "deck.toml"
files = ["ATTRIBUTION.md"]
heights = [2400, 1200]

[build.deck.encoding]
format = "webp"

[[build.images]]
input = "scans"
binding = "lxx-pixels/1"
cards = "cards.toml"
```

An entry's image is its source image with the card list's transforms applied in this order: `rotate`, then `crop`, then the corner mask that `corner_radius` and `mask` describe ([§9.3](#93-cardstoml)). The result is scaled to each height in `heights`, keeping its aspect ratio, encoded, and written under that height's raster root at the entry's asset path ([§9.3](#93-cardstoml)): `h<height>/<asset path>.png`, or `.webp` for a WebP deck. A builder MUST fail when a height is greater than an entry's cropped height, rather than upscale it.

An entry keeps its source image's alpha. An entry without `corner_radius` whose source has no alpha stays opaque.

**The corner mask** is a rounded rectangle with corners of `corner_radius`, bounded by the entry's `mask` or, without one, by the crop or, without one, by the whole rotated image. A `mask` may extend past the image, for a card whose edges the frame has cut off. Pixels outside it become transparent, and its edge is antialiased.

The mask's bounds and the crop are in pixel edges of the rotated source image: pixel (i, j) spans [i, i+1] × [j, j+1].

**Scaling.** An entry `w` pixels wide and `h` tall is scaled to height `H` and width `w·H/h` rounded half up, and at least 1. An entry already `H` tall is written unscaled. Scaling uses a Lanczos filter over alpha-premultiplied color, so a transparent pixel's color never bleeds into the visible ones beside it.

**The content.** A deck's content is its images' pixels before encoding, at every height, with the bytes of its other files. `lxx-deck-content/1` ([§8.5](#85-deck-content)) is its digest, and `[expect].content` checks it. Two builds with the same content may write different package files.

**The encoding** is a delivery choice and no part of the content. Every image of a deck has one encoding. `[build.deck.encoding]` ([§5.2.1](#521-builddeck)) is the recipe author's default, and a builder MAY override it. A PNG is 8-bit RGBA, opaque or not, at its zlib level, with no chunks but `IHDR`, `IDAT` and `IEND`. A WebP is a still image with no metadata: lossless (`VP8L`), or lossy at its quality, with its alpha stored losslessly. PNG and lossless WebP keep every pixel, including the color of a fully transparent one, so decoding a deck's images gives back its content. Lossy WebP doesn't, and the color of a fully transparent pixel in it is unspecified.

**The package.** A deck's package file is a `.tarotdeck` container (DECK.md §2.4). It holds the manifest as `deck.toml`, each of `[build.deck].files` at its included path, and each image at `h<height>/<asset path>` with its encoding's extension. A file in `files` MUST NOT be `deck.toml` or `mimetype`, lie under an `h<height>/` the build writes, or be listed twice. The container is a zip built by the recipe package's rule ([§10](#10-the-recipe-package)), except that its first entry is `mimetype`, holding `application/vnd.arcana-land.tarotdeck+zip`, before the rest in sorted order. lxx names the file `<name>.tarotdeck` and writes the same deck as a directory, `<name>/`, beside it, where `<name>` is the last segment of `[output].identifier` ([§3.3](#33-output)).

The mask's antialiasing and the filter's exact weights are lxx's, which tests the pixels they give against fixed hashes. The encoders' bytes aren't part of the content, so they may differ between builders, and between CPUs.

#### 5.2.1 `[build.deck]`

| Key        | Type                    | Required | Meaning                                |
| ---------- | ----------------------- | -------- | -------------------------------------- |
| `manifest` | included path           | yes      | The deck's manifest                    |
| `heights`  | array of integers > 0   | yes      | Unique with at least 1                 |
| `files`    | array of included paths | no       | Files copied unchanged into the deck   |
| `encoding` | table                   | no       | How the images are encoded, by default |

`[build.deck.encoding]` is the author's default encoding ([§5.2](#52-assemble-deck1)). Without it, and without a builder's override, a builder writes PNG at level 6, which every reader of the Tarot Deck Specification handles. It has a `format`, `"png"` or `"webp"`, and that format's keys. A builder MUST refuse any other key.

| Format   | Key        | Type              | Default | Meaning                                                      |
| -------- | ---------- | ----------------- | ------- | ------------------------------------------------------------ |
| `"png"`  | `level`    | integer, 0–9      | 6       | The zlib compression level                                   |
| `"webp"` | `lossless` | boolean           | false   | Lossless rather than lossy                                   |
| `"webp"` | `quality`  | integer, 0–100    | 90      | Lossy: the quality. Lossless: the effort spent compressing   |
| `"webp"` | `method`   | integer, 0–6      | 4       | The encoder's speed against size: 0 is fastest, 6 smallest   |

```toml
[build.deck.encoding]
format = "webp"
quality = 90
```

This spec does not validate the deck manifest.

#### 5.2.2 `[[build.images]]`

A set of card images.

| Key       | Type          | Required | Meaning                                                                      |
| --------- | ------------- | -------- | ---------------------------------------------------------------------------- |
| `input`   | string        | yes      | The `name` of the `[[input]]` it reads                                       |
| `binding` | term          | yes      | How the cards are identified among the input's images ([§8.3](#83-bindings)) |
| `cards`   | included path | yes      | The card list ([§9.3](#93-cardstoml))                                        |

The input MUST be `fetched` or `build-local`. A builder MUST refuse an image set that reads a `vendored` input.

A fetched image input is a zip archive. A builder checks it by its hash ([§4.2](#42-fetched)), unpacks it, and finds the cards among the images it holds. A build-local image input's cards are found one by one ([§4.3](#43-build-local)).

An entry's identity, its kind and key ([§9.3](#93-cardstoml)), MUST NOT appear in more than one image set's card list.

## 6. Expectations

`[expect]` is OPTIONAL. It states what the build produces, and a builder MUST fail a build that doesn't match.

| Key           | Type        | Meaning                                                                                                               |
| ------------- | ----------- | --------------------------------------------------------------------------------------------------------------------- |
| `sha256`      | sha256      | `assemble-pack/1` only: the hash of the built package file ([§5.1](#51-assemble-pack1))                               |
| `content`     | sha256      | `assemble-deck/1` only: the deck's `lxx-deck-content/1` digest ([§5.2](#52-assemble-deck1), [§8.5](#85-deck-content)) |
| any other key | integer ≥ 0 | A count of something in the output                                                                                    |

`sha256` and `content` are reserved, so neither is a count. Each checks its method's content ([§5](#5-the-build-method)). **A deck recipe MUST NOT set `sha256`**: a deck's package file depends on the encoding and the encoder, so it would fail for other builders. A builder MUST refuse `content` on a pack recipe until a pack method defines a content digest of its own.

**Counts for a deck** are `cards` and `backs`. A deck recipe MUST NOT use any other count key.

**Counts for an esoterica pack** may use any key. `cards` counts the pack's card tables and `groups` its group tables. Any other key is a dotted path inside a card or group table, such as `passages.text`, and counts the values at that path across every card and group. A path that ends in `.*` counts every value under its prefix. So `cards = 78` and `"passages.*" = 312` are both legal.

**An exact recipe states its content to be published.** A linter MUST refuse an exact recipe ([§1.3](#13-terminology)) that doesn't: an exact pack recipe with no `[expect].sha256`, or an exact deck recipe with no `[expect].content`. While a recipe is being written, a builder SHOULD warn when the key is missing, giving the value it built, and MAY build anyway. A recipe with a pin that isn't exact (e.g., a perceptual binding) doesn't determine its content, so it leaves both out.

## 7. The Escape Hatch

`untrusted_build_command` is an unsandboxed mechanism to run an arbitrary command in the build.

Hashes are used to verify the inputs and outputs.

```toml

[[build.text]]
input = "book"
# This book is in a weird custom format, so we invoke our own script
# instead of using a builtin extractor.
extract = { untrusted_build_command = "sh ./extract.sh \"$LXX_INPUT\"" }


# Or if needed, we can replace the entire build method with a script
[build]
untrusted_build_command = ["sh ./build.sh"]
```

A builder runs each command with `sh -c`, in a scratch directory, with this environment:

| Variable         | Extract | Build | Value                                              |
| ---------------- | ------- | ----- | -------------------------------------------------- |
| `LXX_RECIPE_DIR` | yes     | yes   | The recipe directory                               |
| `LXX_INPUT`      | yes     | no    | The verified input file its `[[build.text]]` names |
| `LXX_WORK_DIR`   | no      | yes   | A directory containing every verified input        |
| `LXX_OUT_DIR`    | no      | yes   | The directory the command writes the package to    |

A command MUST NOT be given the input directory or the location of any file other than its own inputs.

In `$LXX_WORK_DIR`, a build-local image input ([§4.3](#43-build-local)) is a directory named after the input, holding each entry at its asset path ([§9.3](#93-cardstoml)) as `<asset path>.png` (e.g., `scans/major_arcana/00.png`, `scans/card_backs/classic.png`). Each is the entry's decoded source pixels, before any transform, re-encoded losslessly as PNG, so a hatch never sees the builder's file names or metadata.

A builder MUST print a warning that names each command before running it. It MUST be able to refuse every hatch (lxx: `lxx build --no-untrusted`) and MUST record each command it ran in the build's provenance. A linter MUST warn about each hatch and in strict mode (lxx: `lxx recipe lint --strict`) MUST treat each one as an error.

A builder doesn't sandbox a hatch or restrict its network access. A hatch that reaches the network may make the build unreproducible.

> Note: a hatch is how a recipe uses a term before it has been implemented in lxx officially.

## 8. The Vocabulary

These are every term format 1 defines. A builder MUST refuse a term it doesn't know.

| Key                        | Term              | Status                                  |
| -------------------------- | ----------------- | --------------------------------------- |
| `[[build.text]].extract`   | `plain/1`         | Defined, [§8.1](#81-extractors)         |
| `[[build.text]].extract`   | `mobi6-html/1`    | Defined, [§8.1](#81-extractors)         |
| `[[build.images]].binding` | `lxx-pixels/1`    | Defined, [§8.3](#83-bindings)           |
| `[[build.text]].parser`    | `spans/1`         | Defined, [§8.4](#84-parsers)            |
| `[build].method`           | `assemble-pack/1` | **Pending**, [§5.1](#51-assemble-pack1) |
| `[build].method`           | `assemble-deck/1` | Defined, [§5.2](#52-assemble-deck1)     |

A recipe MAY name a Pending term. A builder that doesn't yet implement a term MUST refuse to build with it.

### 8.1 Extractors

An extractor and the normalizations after it are a text's pin ([§4](#4-inputs)). Every extractor format 1 defines is exact.

**`plain/1`.** The file's bytes, decoded as UTF-8. Bytes that aren't valid UTF-8 fail the extractor.

**`mobi6-html/1`.** The file is a MOBI 6 ebook. The extractor unpacks its HTML text. The HTML becomes text as follows:

- The output is the document's character data, with character references decoded.
- An LF is emitted at the start and end of each of these elements: `p`, `div`, `br`, `h1`–`h6`, `li`, `tr`, `blockquote`, `table`, `ul`, `ol`, `dt`, `dd`, `hr`, `mbp:pagebreak`.
- The content of `script` and `style` is dropped.
- Character data inside both a `sup` element and an `a` element whose `href` starts with `#` is dropped. These are in-book note references.

> Note: the unpacked HTML depends on the unpacking library, so lxx pins it. If it ever changes its output, that ships as `mobi6-html/2`.

### 8.2 Normalizations

A closed set. Each normalization takes and returns a string.

| Normalization   | Effect                                                                   |
| --------------- | ------------------------------------------------------------------------ |
| `nfc`           | Unicode Normalization Form C                                             |
| `lf`            | CR LF, then any remaining CR, become LF                                  |
| `rstrip`        | Trailing whitespace ([§5.1.1](#511-buildtext)) is removed from each line |
| `squeeze-blank` | A run of three or more LF becomes two, so blank lines never repeat       |
| `trim`          | Leading and trailing LF are removed, then one LF is appended             |

### 8.3 Bindings

A binding is an image set's pin ([§4](#4-inputs)). It identifies each entry of the set's card list among the set's images ([§5.2.2](#522-buildimages)) by a hash of the image, and is exact if two images with the same hash are always the same picture pixel for pixel. A binding also defines how an entry is found among a build-local image input's images ([§4.3](#43-build-local)).

**`lxx-pixels/1`** (exact). The hash of an image's decoded pixels, not its file's bytes, so re-encoding a PNG, stripping its metadata or moving it to another directory doesn't change it. It is the lowercase hex of:

```text
sha256(b"lxx-pixels/1\n" + b"<w>x<h> RGBA8\n" + raw RGBA bytes)
```

where `<w>` and `<h>` are the width and height in decimal, and the raw bytes are the pixels row by row from the top, each pixel's R, G, B and A in that order.

- A file whose extension is `.png`, `.jpg`, `.jpeg`, `.webp`, `.tif` or `.tiff`, in any case, is an image. Every other file isn't, and is never decoded.
- The image is decoded as stored and converted to 8-bit RGBA. No orientation is applied, whether from EXIF or a TIFF tag, and no ICC profile, `gAMA` or `cHRM`.
- An image without alpha has alpha 255 everywhere. A grayscale pixel has R = G = B. A palette or grayscale image with `tRNS` takes its transparency from it.
- An image with more than 8 bits per channel fails, and so does one with more than one frame, such as an animated PNG or WebP or a multi-page TIFF.

> Note: decoding a lossy format such as JPEG isn't exactly specified, so lxx pins its decoder, Pillow, exactly and records its version in a build's provenance.

### 8.4 Parsers

**`spans/1`** reads each canonical text by line ranges listed in that text's span file ([§9.1](#91-spanstoml)). Each span either gives a passage to a target or consumes lines as structure.

- Spans MUST appear in text order and MUST NOT overlap.
- A span's **lines** are those its range names. Its **kept lines** are the ones that aren't blank ([§5.1.1](#511-buildtext)). A span with no kept lines fails.
- A span's recorded `sha256` MUST equal the first 16 hex characters of sha256 over its kept lines joined by LF, encoded as UTF-8. A mismatch fails the build, because either the canonical text has moved or the span is wrong.
- A content span's value is its kept lines joined by two LF characters when `shape = "string"`, or the array of its kept lines when `shape = "paragraphs"`.

### 8.5 Deck Content

**`lxx-deck-content/1`** is the digest of a deck's content ([§5.2](#52-assemble-deck1)) that `[expect].content` holds ([§6](#6-expectations)). It is the lowercase hex of:

```text
sha256(b"lxx-deck-content/1\n" + line + line + …)
```

with one line per file in the deck, sorted by the UTF-8 bytes of its path, each line `<path> <hash>\n`:

-`deck.toml` and each of `[build.deck].files`.

- Each image, once per height `h<height>/<asset path>` ([§9.3](#93-cardstoml)) with no extension, and the `lxx-pixels/1` hash ([§8.3](#83-bindings)) of the RGBA the builder hands to its encoder.
- `mimetype` has no line.

A path with an LF or a space can't be told from the line around it so a builder MUST refuse it rather than hash it.

As an example, a deck with `heights = [2400, 1200]`, `files = ["ATTRIBUTION.md"]` and one card, `major_arcana.00`, hashes these lines (the hashes are invented):

```text
lxx-deck-content/1
ATTRIBUTION.md 1111111111111111111111111111111111111111111111111111111111111111
deck.toml 2222222222222222222222222222222222222222222222222222222222222222
h1200/major_arcana/00 3333333333333333333333333333333333333333333333333333333333333333
h2400/major_arcana/00 4444444444444444444444444444444444444444444444444444444444444444
```

## 9. Included Files

### 9.1 `spans.toml`

The span file of `spans/1`, named by `[[build.text]].spans`. Its line ranges are into that text's canonical text.

| Key        | Type            | Required  | Meaning                                                            |
| ---------- | --------------- | --------- | ------------------------------------------------------------------ |
| `[[span]]` | array of tables | yes       | At least one                                                       |
| `lines`    | string          | yes       | `"N"` or `"N-M"`, 1-based, with N ≤ M, inside the canonical text   |
| `sha256`   | string          | yes       | 16 lowercase hex characters ([§8.4](#84-parsers))                  |
| `target`   | string          | content   | An esoterica target, such as `card."major_arcana.00"`              |
| `key`      | string          | content   | An entry key under the target, such as `passages.text`             |
| `claim`    | string          | structure | What the lines are, without quoting them, such as `"front matter"` |
| `shape`    | string          | no        | `"string"` (default) or `"paragraphs"`. Content spans only         |

A span has either `target` and `key` (content) or `claim` (structure), never both.

### 9.2 `drops.toml`

Lines that the build should consume without producing output (`[[build.text]].drops`). It is an optional table used to mark the build artifact as exact.

Its line ranges are into that text's canonical text.

| Key             | Type            | Required | Meaning                                  |
| --------------- | --------------- | -------- | ---------------------------------------- |
| `schema`        | integer         | yes      | The drops format's version. `1`          |
| `[[drop]]`      | array of tables | no       |                                          |
| `drop[].reason` | string          | yes      | Why, without quoting the text. Non-empty |
| `drop[].lines`  | string          | yes      | A line range, as in `spans.toml`         |

Drops MUST NOT overlap each other. A drop whose lines are all blank fails. Blank lines need no drop ([§5.1](#51-assemble-pack1)).

### 9.3 `cards.toml`

The card list of an image set, named by `[[build.images]].cards`. It has no `schema` key: the recipe's `format` versions it.

Each **entry** is one artwork of the deck, in a table for its kind, and is named by the key DECK.md gives that kind:

| Kind | Table      | Named by | Which is                                                              | Asset path                                                      |
| ---- | ---------- | -------- | --------------------------------------------------------------------- | --------------------------------------------------------------- |
| card | `[[card]]` | `ref`    | A card reference: a canonical ID with an optional `:` and variant key | The canonical ID with `/` for `.`, then `.` and the variant key |
| back | `[[back]]` | `design` | A card back's design key                                              | `card_backs/<design>`                                           |

For example, `ref = "major_arcana.06:two_women"` has the asset path `major_arcana/06.two_women` and `design = "classic"` has `card_backs/classic`. An entry's **identity** is its kind and key, written as `card major_arcana.06:two_women` or `back classic`. A builder's messages name an entry by its identity. Card references and design keys follow DECK.md's grammar and reserved names (DECK.md §3.1.2, §3.2, §4.2). A later DECK.md kind of artwork is added as a table of its own.

Under an exact binding such as `lxx-pixels/1`:

| Key             | Type              | Required  | Meaning                                                                                                       |
| --------------- | ----------------- | --------- | ------------------------------------------------------------------------------------------------------------- |
| `[defaults]`    | table             | no        | A `crop`, a `corner_radius` and a `mask` for every entry of every kind, unless it sets its own                |
| `[[card]]`      | array of tables   | see below | The deck's cards                                                                                              |
| `card[].ref`    | string            | yes       | A card reference                                                                                              |
| `[[back]]`      | array of tables   | see below | The deck's card backs                                                                                         |
| `back[].design` | string            | yes       | A design key                                                                                                  |
| `pixels`        | string            | yes       | In every entry: its `lxx-pixels/1` hash, 64 lowercase hex characters                                          |
| `rotate`        | integer           | no        | In every entry: `90`, `180` or `270`, clockwise                                                               |
| `crop`          | array of integers | no        | In every entry: `[x0, y0, x1, y1]` in the rotated image, with `0 ≤ x0 < x1` and `0 ≤ y0 < y1`, inside it      |
| `corner_radius` | number            | no        | In every entry: greater than 0, in source pixels                                                              |
| `mask`          | array of integers | no        | In every entry: `[x0, y0, x1, y1]` in the rotated image, with `x0 < x1` and `y0 < y1`. MAY lie past the image |
| `[[drop]]`      | array of tables   | no        | An image the build ignores                                                                                    |
| `drop[].pixels` | string            | yes       | Its hash                                                                                                      |
| `drop[].reason` | string            | yes       | Why, without quoting the work. Non-empty                                                                      |

A card list has at least one entry, of any kind: an image set may hold only backs. `[defaults]` holds the image set's `crop`, `corner_radius` and `mask`, rather than the deck, because two image sets may come at different resolutions. An entry's own key overrides the default, and the rules below apply to each entry after its defaults are applied. The transforms are applied in the order `rotate`, `crop`, mask ([§5.2](#52-assemble-deck1)).

- An identity appears at most once in a card list.
- A `mask` without a `corner_radius` is refused, since a square mask would only be a crop.
- The `mask` MUST overlap the crop, or the whole rotated image without one.
- `corner_radius` is at most half the shorter side of the mask's bounds ([§5.2](#52-assemble-deck1)).
- A `crop` MUST lie inside the rotated image, which a builder checks once it has the image.
- Two entries, of any kinds, MAY share `pixels` only if their crops differ, since one image may hold several artworks. No hash is both an entry and a drop.
- For a fetched input, every image in the archive is either an entry or a drop. A card list that reads a build-local input ([§4.3](#43-build-local)) MUST NOT have `[[drop]]`: that input is exactly its entries, and other images under the builder's directory are ignored.

## 10. The Recipe Package

A recipe is published as a zip of its directory, media type `application/vnd.arcana-land.recipe+zip`, built by exactly one rule, so every builder gets the same bytes and the same sha256:

1. Its entries are every regular file under the recipe directory, except the paths outside the recipe ([§2.1](#21-layout)): any with a component that starts with `.`, and `dist` at its root. Each entry's name is the file's path relative to the directory, with `/` separators.
2. Entries are sorted by the UTF-8 bytes of their names. There are no directory entries.
3. Every entry is **stored** (compression method 0), not deflated.
4. Every entry's modification time is `1980-01-01 00:00:00`. Its external attributes are those of a regular file with mode `0644` (`0o100644 << 16`), and its "version made by" names Unix (3).
5. No entry has an extra field or a comment, and the archive has no comment.

> Note: deflate's output isn't fixed across implementations, levels or versions, so two builders could disagree on a deflated zip's hash.

A tool that packages a recipe (lxx: `lxx recipe pack`) MUST lint it first and MUST NOT package a recipe that has a lint error.

## 11. Building

A builder builds a recipe in this order:

1. Read `format` ([§3.1](#31-format)), then validate `arcana-build.toml` and every include. Refuse on any error.
2. Resolve each input: fetch it, read it from the recipe, or find it among the builder's files ([§4.3](#43-build-local)). Check a fetched or vendored file's size and sha256, a build-local image input's cards by their binding hashes, and any other build-local input's file by `accepted`. A text's canonical text is checked in step 3.
3. For each `[[build.text]]`, extract, normalize and check the canonical text ([§5.1.1](#511-buildtext)).
4. Run the build method, or the build hatch ([§7](#7-the-escape-hatch)).
5. Check `[expect]` ([§6](#6-expectations)).
6. Write the package and its provenance.

A failure anywhere stops the build, and the builder writes no package.

**The provenance record** is written beside the package. It lists the recipe's identifier, release and recipe package hash ([§10](#10-the-recipe-package)), the output's identifier, version and package hash, the builder's version and those of the libraries that fix the output's content, the build method, the settings that fix the content, and each entry by its kind, key, input, binding and binding hash. For a deck it also records the content digest ([§8.5](#85-deck-content)) and each image's pixel hash at each height, and, without checking them, the encoding the build used and its package file's sha256. It names no path, file name, time or host, so two builds of one recipe write the same record. lxx writes it as `<kind>-<slug>.provenance.toml`, after the last segment of `[recipe].identifier` ([§3.2](#32-recipe)), since a deck and its companion pack may share a name.

## 12. Linting (Informative)

`lxx recipe lint` checks a recipe before it's published. It validates everything [§2](#2-the-recipe-directory)–[§9](#9-included-files) require, and adds these checks:

| Check                                                                                                  | Level                           | Applies to                         |
| ------------------------------------------------------------------------------------------------------ | ------------------------------- | ---------------------------------- |
| A file that isn't UTF-8                                                                                | error                           | every recipe                       |
| A line containing 100 or more characters in a row from the base64 alphabet (a sha256 is 64 and passes) | error                           | every recipe                       |
| A file nothing references, besides `arcana-build.toml` (packaging would publish it)                    | warning                         | every recipe                       |
| A symbolic link anywhere                                                                               | error                           | every recipe                       |
| A hatch                                                                                                | warning, error under `--strict` | every recipe                       |
| The running lxx doesn't satisfy `[requires].lxx`                                                       | warning                         | every recipe                       |
| An exact pack recipe with no `[expect].sha256`, or an exact deck recipe with no `[expect].content`     | error                           | every recipe                       |
| An input that no `[[build.text]]` or `[[build.images]]` names                                          | warning                         | recipes whose build isn't a hatch  |
| A TOML key or string value over 280 characters (a heuristic for quoted prose)                          | error                           | recipes with a `build-local` input |
| A file that isn't TOML, which lint can't check for text                                                | warning                         | recipes with a `build-local` input |
| A string equal to the base name of a file in lxx's input index                                         | error, skipped without an index | recipes with a `build-local` input |

The base-name check needs the index lxx keeps of files under the input directory (`--input-dir` or `$LXX_INPUT_DIR`), which it reads as the last build left it. Without one, lint skips the check.

Each finding is one line: the level, the file, the TOML key path and a message. **A finding never quotes a value from the recipe**, so a CI log can't carry text from the work. A key that might be prose is shown as `"…"`.

The checks that keep text out apply only to recipes with a `build-local` input, which is what they protect. A recipe built entirely from open, fetched works may quote names and short titles from them.

## Appendix A: Open Questions

| Question                                                                                                                                                    | Where it's decided                             |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------- |
| Whether a perceptual binding is added                                                                                                                       | Its own revision ([§8.3](#83-bindings))        |
| What package file `[expect].sha256` covers for a pack, and the document's key order and TOML serialization, which fix its bytes                             | `lxx build` ([§5.1](#51-assemble-pack1))       |
| The keys of `[build.meta]`: which are the pack's `[meta]`, which order its entries, and whether the pack's work and license come from it                    | `lxx build` ([§5.1](#51-assemble-pack1))       |
| What a pack's provenance record adds for its texts and hatches                                                                                              | `lxx build` ([§11](#11-building))              |
| Whether `plain/1` keeps or removes a leading byte order mark                                                                                                | `plain/1` ([§8.1](#81-extractors))             |
| Which Unicode version `nfc` and the whitespace definition follow. lxx's Python 3.14 has Unicode 16.0, and Python 3.15 has 17.0                              | This document ([§8.2](#82-normalizations))     |
| Whether `[output].identifier` must be a qualified identifier with a type segment matching `kind`                                                            | This document ([§3.3](#33-output))             |
| Whether a recipe zip needs DECK.md's rule of a stored `mimetype` entry first. If it's adopted, recipes already published keep their bytes                   | specifications ([§10](#10-the-recipe-package)) |

## Appendix B: Examples

Hashes in these examples are invented.

**An esoterica pack from an open, fetched text.** Pixie Harris's CC0 guidebook:

```toml
format = 1

[recipe]
identifier = "org.example/recipe/esoterica-example-tarot-meanings"
release = 1
summary = "Builds the esoterica pack for the Example Tarot deck"

[output]
kind = "esoterica"
identifier = "org.example/esoterica/example-tarot-meanings"
version = "1.0"

[requires]
lxx = ">=0.2"

[[input]]
name = "book"
kind = "fetched"
url = ["https://example.org/example-tarot-meanings/text.txt"]
sha256 = "1111111111111111111111111111111111111111111111111111111111111111"
size = 4096

[build]
method = "assemble-pack/1"

[build.meta]
schema_version = "1.0"
name = "Example Tarot Meanings"
passage_order = ["text"]

[[build.text]]
input = "book"
extract = "plain/1"
normalize = ["nfc", "lf", "rstrip", "squeeze-blank", "trim"]
sha256 = "2222222222222222222222222222222222222222222222222222222222222222"
lines = 120
coverage = "full"
parser = "spans/1"
spans = "spans.toml"
drops = "drops.toml"

[expect]
cards = 2
"passages.*" = 2
sha256 = "3333333333333333333333333333333333333333333333333333333333333333"
```

Its `spans.toml`:

```toml
[[span]]
lines = "1-2"
sha256 = "0123456789abcdef"
claim = "front matter"

[[span]]
lines = "3-10"
sha256 = "fedcba9876543210"
target = 'card."major_arcana.00"'
key = "passages.text"
```

**The same kind of pack from a build-local ebook.** Standard Playing Cards' guidebook, which a builder must own. Only `[[input]]` and the text's `extract` differ:

```toml
[[input]]
name = "book"
kind = "build-local"
label = "Standard Tarot Meanings ebook"

[[input.accepted]]
sha256 = "4444444444444444444444444444444444444444444444444444444444444444"
size = 1048576
format = "mobi"
label = "first ebook release"

[[input.accepted]]
sha256 = "5555555555555555555555555555555555555555555555555555555555555555"
size = 1050112
format = "mobi"
label = "corrected ebook"

[[build.text]]
input = "book"
extract = "mobi6-html/1"
normalize = ["nfc", "lf", "rstrip", "squeeze-blank", "trim"]
sha256 = "2222222222222222222222222222222222222222222222222222222222222222"
lines = 120
coverage = "full"
parser = "spans/1"
spans = "spans.toml"
drops = "drops.toml"
```

**A pack from two texts.** Courts & Cups' guidebook and its Extra Majors booklet, both build-local PDFs extracted by a hatch. Each text has its own span file, whose lines are into that text alone. The pack uses the whole guidebook but only some of the booklet:

```toml
[build]
method = "assemble-pack/1"

[[build.text]]
input = "guidebook"
extract = { untrusted_build_command = 'pdftotext -layout -enc UTF-8 "$LXX_INPUT" -' }
normalize = ["nfc", "lf", "rstrip", "squeeze-blank", "trim"]
sha256 = "8888888888888888888888888888888888888888888888888888888888888888"
lines = 412
coverage = "full"
parser = "spans/1"
spans = "spans.guidebook.toml"

[[build.text]]
input = "extra-majors"
extract = { untrusted_build_command = 'pdftotext -layout -enc UTF-8 "$LXX_INPUT" -' }
normalize = ["nfc", "lf", "rstrip", "squeeze-blank", "trim"]
sha256 = "9999999999999999999999999999999999999999999999999999999999999999"
lines = 64
coverage = "partial"
parser = "spans/1"
spans = "spans.extra-majors.toml"
```

**A deck from fetched scans.** Pixie Harris's CC0 deck:

```toml
format = 1

[recipe]
identifier = "org.example/recipe/deck-example-tarot"
release = 2
summary = "Builds the Example Tarot .tarotdeck package."

[output]
kind = "deck"
identifier = "org.example/deck/example-tarot"
version = "1.0.0"

[requires]
lxx = ">=0.2"

[[input]]
name = "scans"
kind = "fetched"
url = [
    "https://example.org/example-tarot/scans.zip",
    "https://archive.example.org/example-tarot/scans.zip",
]
sha256 = "6666666666666666666666666666666666666666666666666666666666666666"
size = 52428800

[build]
method = "assemble-deck/1"

[build.deck]
manifest = "deck.toml"
files = ["ATTRIBUTION.md"]
heights = [2400, 1200]

[build.deck.encoding]
format = "webp"

[[build.images]]
input = "scans"
binding = "lxx-pixels/1"
cards = "cards.toml"

[expect]
cards = 2
backs = 1
content = "7777777777777777777777777777777777777777777777777777777777777777"
```

**A deck from a builder's own card images.** Standard Tarot, which a builder must provide as one image file per card, cropped card by card. Each face's rounded corners run past the frame's bottom edge, so `mask` places the card and one `corner_radius` serves the deck. The `[[input]]` and image set:

```toml
[[input]]
name = "scans"
kind = "build-local"
label = "cropped card scans"

[build]
method = "assemble-deck/1"

[build.deck]
manifest = "deck.toml"
heights = [2400, 1200, 750]

[[build.images]]
input = "scans"
binding = "lxx-pixels/1"
cards = "cards.toml"
```

Its `cards.toml`:

```toml
[defaults]
corner_radius = 50

[[card]]
ref = "major_arcana.00"
pixels = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
mask = [-2, 1, 1503, 2712]

[[back]]
design = "default"
pixels = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
mask = [-1, 0, 1502, 2710]
```
