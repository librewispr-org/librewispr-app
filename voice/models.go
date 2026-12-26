// SPDX-License-Identifier: AGPL-3.0-or-later

package voice

import "strings"

// A File is fetched from a fixed place, and used only if it is exactly this one.
type File struct {
	url, sha string
	size     int64
}

func (f File) name() string { return f.url[strings.LastIndex(f.url, "/")+1:] }

type Model struct {
	id, label string   // the id is what programs ask for
	files     []File   // the second one, if there is one, turns sound or pictures into something that the model understands
	own       []string // the user's own files instead, by path
	args      []string // for the engine
	languages []string // of a speech model. Empty: not known
}

const mb = 1_000_000

var fourteen = strings.Fields("ar de el en es fr it ja ko nl pl pt vi zh")

const (
	hf     = "https://huggingface.co/"
	cohere = hf + "ggml-org/cohere-transcribe-2.0-GGUF/resolve/b26fe47af11efd31155c56ae45299a56840fcfb8/"
	nano   = hf + "ggml-org/cohere-transcribe-2.0-nano-GGUF/resolve/b136349f147af4160b079e667e00601eda37a4a8/"
	edit   = hf + "OpenWhispr/openwhispr-text-edit-"
	qwen   = hf + "unsloth/Qwen3.5-9B-GGUF/resolve/3885219b6810b007914f3a7950a8d1b469d598a5/"
)

// What is known about each model is in docs/voice-server.md. The same files are used by LibreWispr itself, where it offers the same model.
var (
	listens = []string{"--ctx-size", "4096"}
	tidies  = []string{"--ctx-size", "8192", "--spec-type", "ngram-cache", "--spec-draft-n-max", "32"} // clean-up mostly copies, so guess ahead from the input
	writes  = []string{"--ctx-size", "16384"}

	speechModels = []*Model{
		{id: "cohere-transcribe-2.0", label: "Cohere Transcribe 2.0, full precision", args: listens, languages: fourteen, files: []File{
			{cohere + "cohere-transcribe-2.0-BF16.gguf", "6a4e2ec4e9833bdd5e6923421e7c19089d9963d6a9a843e6c32b3491a63a60ac", 302 * mb},
			{cohere + "mmproj-cohere-transcribe-2.0-BF16.gguf", "212e7653fc63af592a0e6cb71ee1027c30f9bd13299bb567d6c71931885c0342", 3954 * mb}}},
		{id: "cohere-transcribe-2.0-q8", label: "Cohere Transcribe 2.0", args: listens, languages: fourteen, files: []File{
			{cohere + "cohere-transcribe-2.0-Q8_0.gguf", "5f116bff673ecc27741874ee67d1a21e81afac19ea6bdf0444a49d91dbf1077b", 161 * mb},
			{cohere + "mmproj-cohere-transcribe-2.0-Q8_0.gguf", "0e454afa0be67a1bd0b9bd9ee04ddd3edaec613a0ba709d0ef9b067000b94a7a", 2105 * mb}}},
		{id: "cohere-transcribe-2.0-nano", label: "Cohere Transcribe 2.0 Nano", args: listens, languages: fourteen, files: []File{
			{nano + "cohere-transcribe-2.0-nano-Q8_0.gguf", "f74c2d3aad7fd4d21a35d4f073c52f773174f23f08e45714310defbc5ca711b7", 90 * mb},
			{nano + "mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf", "8d63b09ac86cea21f190e35a3e7dabd0a1357499590fa9c7984c6e72c51ef90c", 383 * mb}}},
	}
	cleanupModels = []*Model{
		{id: "text-edit-2b", label: "Text Edit 2B", args: tidies, files: []File{
			{edit + "2b-GGUF/resolve/c4bd05d030210d4da0389a15e17e991e0d932c1b/openwhispr-text-edit-2b-v1-Q4_K_M.gguf", "2e5df29a27a68d005b2fc32cc65c879f36b0f3cedf1d38f2e82bc838b6723f98", 1274 * mb}}},
		{id: "text-edit-0.8b", label: "Text Edit 0.8B", args: tidies, files: []File{
			{edit + "0.8b-GGUF/resolve/10d3c105d746f24f3ea7e18b151fef77ef62a39b/openwhispr-text-edit-0.8b-v1-Q4_K_M.gguf", "ff8c0e370a6be9cc4e0cc7937fe2cc14a3257a657d73e72c688e6de5248733a2", 529 * mb}}},
	}
	writerModels = []*Model{
		{id: "qwen3.5-9b", label: "Qwen 3.5 9B", args: writes, files: []File{
			{qwen + "Qwen3.5-9B-Q8_0.gguf", "809626574d0cb43d4becfa56169980da2bb448f2299270f7be443cb89d0a6ae4", 9528 * mb},
			{qwen + "mmproj-F16.gguf", "f70dc3509053962b0d0d3ee8a7eacebf5d60aa560cad78254ae8698516ae029f", 918 * mb}}},
	}
)

// A Choice is which models suit a card with so much memory of its own.
type Choice struct {
	gb                      float64
	speech, cleanup, writer *Model
}

// A larger card doesn't get a larger speech model, because there is no open one that hears better. What it gets is a model that writes.
var choices = []Choice{
	{22, speechModels[0], cleanupModels[0], writerModels[0]},
	{9, speechModels[0], cleanupModels[0], nil},
	{5, speechModels[1], cleanupModels[0], nil},
	{0, speechModels[2], cleanupModels[1], nil},
}

func suits(gb float64) Choice {
	for _, c := range choices {
		if gb >= c.gb {
			return c
		}
	}
	return choices[len(choices)-1]
}

// A Build is llama.cpp as its makers publish it.
type Build struct {
	kind, label string
	files       []File
}

const (
	release  = "b13683"
	releases = "https://github.com/ggml-org/llama.cpp/releases/download/" + release + "/"
)

// CUDA 12 and not 13, because it runs with every driver from version 525 on.
var builds = map[string]Build{
	"cuda": {"cuda", "CUDA", []File{
		{releases + "llama-" + release + "-bin-ubuntu-cuda-12.8-x64.tar.gz", "433ecf5a3739a999b839bcaac7cc12618254d7c436313d3fa7afe3645cfac84d", 244420169},
		{releases + "cudart-llama-" + release + "-bin-ubuntu-cuda-12.8-x64.tar.gz", "4263b9acd889cbb0adb9a2702fd9ae62f8a88d7cf83ff03d422794cf04d8f35d", 594379726}}},
	"vulkan": {"vulkan", "Vulkan", []File{{releases + "llama-" + release + "-bin-ubuntu-vulkan-x64.tar.gz", "73d78f3a5e5808b915a7e66f33e19a928196e54f0a74067049f5a9d4e27aaacc", 29504928}}},
	"cpu":    {"cpu", "processor", []File{{releases + "llama-" + release + "-bin-ubuntu-x64.tar.gz", "1281913e3e54566a8bb2f2bea9303f9554cabe8139c88d84626abd00757f29c3", 24819461}}},
}

func byID(all []*Model, id string) *Model {
	for _, m := range all {
		if m.id == id {
			return m
		}
	}
	return nil
}
