/**
 * Pick a CSV (symbol, quantity, avg cost) and import it into the portfolio.
 * Reuses expo-document-picker + importPortfolioCsv; calls onImported() to
 * refetch on success. Phase: mobile parity v2.
 */
import { useState } from "react";
import { View } from "react-native";
import * as DocumentPicker from "expo-document-picker";
import { Button, Txt } from "../ui";
import { importPortfolioCsv } from "../lib/importCsv";

export function ImportPortfolioButton({ onImported }: { onImported: () => void }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  async function pick() {
    if (busy) return;
    setMsg(null);
    try {
      const res = await DocumentPicker.getDocumentAsync({
        type: ["text/csv", "text/comma-separated-values", "application/vnd.ms-excel", "*/*"],
        copyToCacheDirectory: true,
        multiple: false,
      });
      if (res.canceled || !res.assets?.length) return;
      const asset = res.assets[0];
      setBusy(true);
      const result = await importPortfolioCsv({ uri: asset.uri, name: asset.name, mimeType: asset.mimeType });
      if (result.ok) {
        const skipped = result.skipped?.length ? ` · ${result.skipped.length} skipped` : "";
        setMsg(`Imported ${result.imported ?? 0} positions${skipped}.`);
        onImported();
      } else {
        setMsg(`Error: ${result.error || "import failed"}`);
      }
    } catch (e) {
      setMsg(`Error: ${e instanceof Error ? e.message : "couldn't pick file"}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <View style={{ gap: 8 }}>
      <Button title={busy ? "Importing…" : "Import CSV"} variant="secondary" disabled={busy} onPress={() => void pick()} />
      {msg ? <Txt variant="caption" tone={msg.startsWith("Error") ? "bad" : "good"}>{msg}</Txt> : null}
    </View>
  );
}
