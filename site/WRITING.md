# Writing for the site

Policy: keep it simple. Use plain words. Get the structure and the flow right first, then the sentences.

This page is the one set of rules for the English text of the site (`site/content/`). People and reviewers use the same page.

The rules come from the Google developer documentation style guide, the Microsoft Writing Style Guide and plain-language guidance. They keep only what the site needs. A machine checks words (Vale, with the setup in `.vale.ini`). A reviewer checks structure and flow.

A second review is a recommendation, not a gate. Have one review by a model, or a person, other than the one that wrote the text. The gate that a machine can run is `just site-check`.

## 1. Structure (first)

1. Give each page one purpose. In the first one or two sentences, say what the reader learns or can do.
2. Make the headings tell the story. Read the headings alone: the flow must hold. A heading says what is in the section. Do not use empty headings such as `Overview` or `Details`.
3. Give each paragraph one point. The first sentence of a paragraph is its point.
4. Write steps in order as a numbered list: one action per step, with the command and the result to expect. Write items with no order as a bullet list. Put things that you compare in a table.
5. Link to an earlier page when you rely on it. Do not use a concept before you define it.
6. Do not mix the kinds of page. A tutorial (the quickstart) has the reader do things. An explanation says why. A reference (the envelope, the ledger) gives facts only.

## 2. Words

1. Use everyday words. Do not use jargon, trade buzzwords or rare words. For example, write `use` for `leverage`, `utilize` and `facilitate` (`help`). Never write `robust`, `seamless`, `cutting-edge` or `game-changer`.
2. Define each agentapp term (command, machine, transition, subject, envelope, ledger, actor) in one sentence where it first appears. Do not name the same thing in two ways.
3. Spell out an abbreviation the first time. Skip this for widely known ones, such as `CI`, `JSON`, and `Git`.
4. Do not exaggerate. Never write `powerful`, `blazing fast`, `simply`, `just` or `easy`. Give facts and numbers.
5. Do not put a release number of agentapp in the text of a page. State only the Python version it needs.

## 3. Sentences

1. Keep them short. Aim for 25 words or fewer, with one idea each.
2. Use the active voice and the present tense. Address the reader as `you`, and write steps as commands.
3. Avoid stacked negatives and roundabout phrases.
4. Write code, commands, and file names as `code`. Show output only if you ran the command. A page may describe the expected result in a sentence instead of pasting output.
5. State only what the repository shows. The project is a prototype, so do not promise what it does not do. Link to the known limitations instead of copying them.

## 4. What a review checks

- Structure: do the headings alone tell the story? Does each page and paragraph have one purpose? Is the order of prerequisites right?
- Words: jargon, rare words, terms with no definition, and the same thing named in different ways.
- Facts: do the commands and results match the code and the README?
- Say where each problem is (file and heading) and offer a corrected sentence. Do not raise changes of taste.

## Check before you commit

Run `just site-check` from the root of the repository. It builds the site and runs Vale on `site/content/` and on this file.
