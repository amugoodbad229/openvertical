import {
  BrainCircuit,
  Check,
  CircleDot,
  Compass,
  Cpu,
  Flame,
  KeyRound,
  Monitor,
  Orbit,
  Search,
  Terminal,
} from "@/lib/keyline";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { AUTH_PROVIDERS, providerModeLabel } from "@/lib/studio";
import type {
  AuthMode,
  AuthProviderId,
  AuthProviderOption,
  ProviderRoutingInfo,
} from "@/types/simulation";

interface SubscriptionModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  providerId: AuthProviderId;
  onSelectProvider: (id: AuthProviderId) => void;
  providerStatus?: Record<string, ProviderRoutingInfo>;
}

const SECTIONS: Array<{ mode: AuthMode; title: string; note: string }> = [
  {
    mode: "subscription_oauth",
    title: "Subscriptions",
    note: "Uses the sign-in session already present on this machine.",
  },
  {
    mode: "api_key",
    title: "API keys",
    note: "Keys are read by the backend from environment variables.",
  },
  {
    mode: "local_endpoint",
    title: "Local models",
    note: "OpenAI-compatible servers running on this machine or your network.",
  },
];

function ProviderIcon({ provider, className }: { provider: AuthProviderOption; className?: string }) {
  if (provider.id === "lmstudio-local") return <Monitor className={className} />;
  if (provider.id === "ollama-local") return <Cpu className={className} />;
  switch (provider.vendor) {
    case "Anthropic":
      return <BrainCircuit className={className} />;
    case "OpenAI":
      return <CircleDot className={className} />;
    case "Google Antigravity":
      return <Orbit className={className} />;
    case "OpenCode":
      return <Terminal className={className} />;
    case "DeepSeek":
      return <Search className={className} />;
    case "OpenRouter":
      return <Compass className={className} />;
    case "Fireworks":
      return <Flame className={className} />;
    default:
      return <KeyRound className={className} />;
  }
}

function providerState(provider: AuthProviderOption, info: ProviderRoutingInfo | undefined) {
  if (provider.mode === "subscription_oauth") {
    const ready = Boolean(info?.configured);
    return {
      label: ready ? "Session found" : "Sign in locally",
      detail: info?.credential_source || provider.authHint,
      ready,
      tone: ready ? "text-pass" : "text-warn",
    };
  }
  if (provider.mode === "local_endpoint") {
    return {
      label: "Local endpoint",
      detail: info?.base_url || provider.defaultBaseUrl || provider.authHint,
      ready: true,
      tone: "text-ink-3",
    };
  }
  const ready = Boolean(info?.configured);
  return {
    label: ready ? "Key set" : "Key not set",
    detail: ready
      ? (info?.env_var || provider.envVar || "Environment variable") + " is available"
      : "Set " + (provider.envVar || "the API key") + " in the backend environment",
    ready,
    tone: ready ? "text-pass" : "text-warn",
  };
}

export function SubscriptionModal({
  open,
  onOpenChange,
  providerId,
  onSelectProvider,
  providerStatus = {},
}: SubscriptionModalProps) {
  const activeProvider = AUTH_PROVIDERS.find((provider) => provider.id === providerId) ?? AUTH_PROVIDERS[0];
  const activeInfo = providerStatus[providerId];
  const activeState = providerState(activeProvider, activeInfo);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        onOpenAutoFocus={(event) => event.preventDefault()}
        className="flex max-h-[88vh] w-[96vw] flex-col gap-0 overflow-hidden rounded-xl border border-line bg-surface-1 p-0 text-ink shadow-[0_28px_90px_rgba(0,0,0,0.58)] sm:max-w-3xl"
      >
        <DialogHeader className="shrink-0 border-b border-line px-5 pb-4 pt-5 pr-12">
          <DialogTitle className="text-[18px] font-semibold tracking-[-0.015em] text-ink">
            Model provider
          </DialogTitle>
          <DialogDescription className="mt-1 max-w-2xl text-[11.5px] leading-relaxed text-ink-3">
            Choose the route for the next mission. The browser stores only the provider name;
            credentials stay in the backend environment or your local sign-in session.
          </DialogDescription>
        </DialogHeader>

        <div className="shrink-0 px-5 pt-4">
          <div className="flex items-start gap-3 rounded-lg border border-line bg-surface-0 px-3.5 py-3">
            <span
              className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-md border border-line-strong bg-surface-1"
              style={{ color: activeProvider.accent }}
            >
              <ProviderIcon provider={activeProvider} className="size-4" />
            </span>
            <div className="min-w-0 flex-1">
              <div className="text-[10.5px] text-ink-4">Current route</div>
              <div className="mt-0.5 truncate text-[12.5px] font-medium text-ink">
                {activeProvider.label}
                <span className="font-normal text-ink-3"> / {providerModeLabel(activeProvider.mode)}</span>
              </div>
              <div className="mt-1 truncate text-[10.5px] text-ink-4">
                {activeState.detail}
              </div>
            </div>
            <span className="flex shrink-0 items-center gap-1.5 pt-1 text-[10.5px] text-ink-3">
              <span
                className="size-1.5 rounded-full"
                style={{ backgroundColor: activeState.ready ? "var(--chart-positive)" : "var(--chart-4)" }}
              />
              {activeState.label}
            </span>
          </div>
          {activeInfo?.warning && (
            <p className="mt-2 text-[10.5px] leading-relaxed text-warn">{activeInfo.warning}</p>
          )}
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-5 pb-5 pt-4">
          <div className="space-y-5">
            {SECTIONS.map((section) => {
              const providers = AUTH_PROVIDERS.filter((provider) => provider.mode === section.mode);
              return (
                <section key={section.mode}>
                  <div className="mb-2 flex items-end justify-between gap-3">
                    <div>
                      <h3 className="text-[11.5px] font-semibold text-ink-2">{section.title}</h3>
                      <p className="mt-0.5 text-[10.5px] text-ink-4">{section.note}</p>
                    </div>
                    <span className="ov-num text-[10px] text-ink-4">{providers.length}</span>
                  </div>
                  <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
                    {providers.map((provider) => {
                      const active = provider.id === providerId;
                      const state = providerState(provider, providerStatus[provider.id]);
                      return (
                        <button
                          key={provider.id}
                          type="button"
                          onClick={() => {
                            onSelectProvider(provider.id);
                            onOpenChange(false);
                          }}
                          className={
                            "grid w-full grid-cols-[30px_minmax(0,1fr)_auto] items-start gap-3 border-b border-line px-3.5 py-3 text-left transition-colors last:border-b-0 " +
                            (active ? "bg-surface-2" : "hover:bg-surface-1")
                          }
                        >
                          <span
                            className="flex size-7 items-center justify-center rounded-md border border-line-strong bg-surface-1"
                            style={{ color: provider.accent }}
                          >
                            <ProviderIcon provider={provider} className="size-3.5" />
                          </span>
                          <span className="min-w-0">
                            <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                              <span className="text-[12px] font-medium text-ink">{provider.label}</span>
                              <span className="text-[10px] text-ink-4">
                                {provider.vendor} / {providerModeLabel(provider.mode)}
                              </span>
                            </span>
                            <span className="mt-1 block text-[10.5px] leading-relaxed text-ink-3">
                              {provider.description}
                            </span>
                            <span className="mt-1 block truncate font-mono text-[9.5px] text-ink-4">
                              {state.detail}
                            </span>
                            {providerStatus[provider.id]?.warning && (
                              <span className="mt-1 block text-[9.5px] leading-snug text-warn">
                                {providerStatus[provider.id]?.warning}
                              </span>
                            )}
                          </span>
                          <span className="flex min-w-[82px] items-center justify-end gap-1.5 pt-0.5 text-right text-[10px] text-ink-3">
                            {active ? (
                              <Check className="size-3.5 text-copper" />
                            ) : (
                              <span
                                className="size-1.5 rounded-full"
                                style={{
                                  backgroundColor: state.ready
                                    ? "var(--chart-positive)"
                                    : "var(--chart-4)",
                                }}
                              />
                            )}
                            {active ? "Selected" : state.label}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </section>
              );
            })}
          </div>
        </div>

        <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-line bg-surface-0/60 px-5 py-3.5">
          <p className="max-w-xl text-[10.5px] leading-relaxed text-ink-4">
            The local orchestrator records this choice in the mission status. Configure provider
            keys in the backend environment before connecting an external agent runner.
          </p>
          <button
            type="button"
            onClick={() => onOpenChange(false)}
            className="h-8 rounded-md bg-copper px-4 text-[11.5px] font-medium text-[#17120e] transition-colors hover:bg-copper-2"
          >
            Done
          </button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
