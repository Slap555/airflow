/// <reference types="vite/client" />

export const appIcon = new URL("../../../macos/Resources/AppIcon.png", import.meta.url).href;

// Keep the original artwork in one place. Vite bundles only the referenced assets.
const providerAssets = import.meta.glob<string>(
  "../../../macos/Resources/Providers/*.png", { eager: true, query: "?url", import: "default" },
);
const LOGOS: Record<string, string> = {
  key: "openrouter", gemini: "gemini-color", vercel: "vercel",
  openai: "openai", chatgpt: "openai", anthropic: "claude-color", claude: "claude-color",
  deepseek: "deepseek-color", groq: "groq", xai: "xai", mistral: "mistral-color",
  together: "together-color", fireworks: "fireworks-color", cerebras: "cerebras-color",
  nvidia: "nvidia-color", huggingface: "huggingface-color", local: "llamacpp-color",
  ollama: "ollama", lmstudio: "lmstudio", vllm: "vllm-color",
};
export function providerLogo(name: string): string | undefined {
  return providerAssets["../../../macos/Resources/Providers/" + LOGOS[name] + ".png"];
}

const NAMES: Record<string, string> = {
  key: "OpenRouter", gemini: "Gemini", vercel: "Vercel", openai: "OpenAI", chatgpt: "ChatGPT",
  anthropic: "Anthropic", claude: "Claude", deepseek: "DeepSeek", groq: "Groq",
  xai: "xAI", mistral: "Mistral", together: "Together", fireworks: "Fireworks",
  cerebras: "Cerebras", nvidia: "NVIDIA", huggingface: "Hugging Face", local: "llama.cpp",
  ollama: "Ollama", lmstudio: "LM Studio", vllm: "vLLM",
};
export const providerName = (name: string) => NAMES[name] ?? name;
