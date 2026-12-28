`common-en.txt`: the 30,000 most frequent English words, most frequent first, from
[wordfreq](https://github.com/rspeer/wordfreq) by Robyn Speer. The data is CC BY-SA 4.0, which may be
used in GPLv3 projects. LibreWispr uses it to tell everyday words from the ones that are special to you.

`names-en.txt`: first names, and a few surnames, that are among those words and mean nothing else in English. Written by
hand for LibreWispr. "Mark", "Grace" and "Frank" aren't in it, because "mark", "grace" and "frank" are words too.

`sample.wav`: six seconds of English for timing the speech models, see [docs/models.md](../../docs/models.md). Nobody's voice: made for LibreWispr with
[Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) (Apache 2.0), and free to use like the rest of LibreWispr.

`meanings-en.npz`: what English words mean, as numbers, for finding a place in a chat that somebody asks about in other words. Three plain tables of numbers, which LibreWispr reads without running anything in them. It is
[potion-base-8M](https://huggingface.co/minishlab/potion-base-8M) by MinishLab (MIT), at half its dimensions and rounded to a byte for each number. MinishLab made it from
[bge-base-en-v1.5](https://huggingface.co/BAAI/bge-base-en-v1.5) by BAAI (MIT). `evals/meanings.py` makes the same file again, byte for byte. The licence of both:

> MIT License
>
> Copyright (c) 2024 Thomas van Dongen (MinishLab, model2vec)
> Copyright (c) 2022 staoxiao (BAAI, FlagEmbedding)
>
> Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without
> limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following
> conditions:
>
> The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO
> EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR
> THE USE OR OTHER DEALINGS IN THE SOFTWARE.
