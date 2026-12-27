// The same rule as guard.py, for Pi: stop only your own processes, by PID, never every process with some name.
const BY_NAME = /taskkill\b[^|&;\n]*?\s\/{1,2}(im|fi)\b|\b(pkill|killall)\b|\b(stop-process|spps|kill)\b[^|;&\n]*?\s-(name|processname)\b|\b(get-process|gps)\b[^;\n]*\|\s*(stop-process|spps|kill)\b|\bwmic\b[^\n]*\b(delete|terminate)\b/i;

export default function (pi: any) {
  pi.on("tool_call", (event: any) => {
    if (BY_NAME.test(String(event.input?.command ?? ""))) {
      return { block: true, reason: "That stops processes by name, including ones that are not yours. Stop only a process you started, using its PID." };
    }
  });
}
