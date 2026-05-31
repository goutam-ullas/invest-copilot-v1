import { ScrollView } from "react-native";
import { space } from "@dawo/tokens";
import { Screen, Section, Card, Txt, Pill } from "../../ui";

export default function ChatScreen() {
  return (
    <Screen edges={["top"]}>
      <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
        <Txt variant="title" weight="800">Ask Dawo</Txt>
        <Pill tone="warn">Research · not personalized advice</Pill>

        <Section title="Streaming chat">
          <Card>
            <Txt tone="muted" variant="small">
              The streaming chat (via expo/fetch → core.streamAdvisorMessage) with token-by-token
              rendering and artifact sheets lands in P7.
            </Txt>
          </Card>
        </Section>
      </ScrollView>
    </Screen>
  );
}
