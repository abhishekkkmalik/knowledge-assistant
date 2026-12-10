import type { ConversationDetail, ModelChoice, ModelInfo, Models } from "../../api/types";

/** A setting's value as shown: "medium" -> "Medium", "on" -> "Thinking on". */
export function settingLabel(info: ModelInfo | undefined, value: string | null | undefined): string {
  if (!value) return "";
  if (info?.setting?.kind === "thinking" || value === "on" || value === "off") return value === "on" ? "Thinking on" : "Thinking off";
  return value.charAt(0).toUpperCase() + value.slice(1);
}

/** The model and setting a chat uses: the chat's own pick, else the last pick for new chats,
 *  else the server's default. A pick that is no longer available falls back the same way. */
export function chooseFor(
  models: Models | undefined,
  conv: Pick<ConversationDetail, "model" | "reasoning"> | undefined,
  newChatModel: string,
  reasoningByModel: Record<string, string>,
): ModelChoice & { info?: ModelInfo } {
  if (!models) return { model: conv?.model || newChatModel, reasoning: conv?.reasoning ?? null };
  const usable = (m?: string | null) => !!m && models.models.some((x) => x.name === m && x.usable);
  const model = usable(conv?.model) ? conv!.model! : usable(newChatModel) ? newChatModel : models.default;
  const info = models.models.find((m) => m.name === model);
  const setting = info?.setting;
  if (!setting) return { model, reasoning: null, info };
  const ok = (v?: string | null): v is string => !!v && setting.choices.includes(v);
  const reasoning =
    conv?.model === model && ok(conv.reasoning) ? conv.reasoning
      : ok(reasoningByModel[model]) ? reasoningByModel[model]
        : setting.default;
  return { model, reasoning, info };
}
