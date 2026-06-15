import React from "react";
import { View, Pressable, StyleSheet } from "react-native";
import { Gesture, GestureDetector } from "react-native-gesture-handler";
import Animated, {
  useSharedValue,
  useAnimatedStyle,
  withSpring,
  runOnJS,
} from "react-native-reanimated";
import { radius, space, fontSize } from "@dawo/tokens";
import { useTheme } from "../theme/ThemeProvider";
import { Txt } from "./primitives";
import { haptic } from "../lib/haptic";

type SwipeActionItem = {
  label: string;
  color: string;
  onPress: () => void;
};

type SwipeActionProps = {
  children: React.ReactNode;
  rightActions?: SwipeActionItem[];
  actionWidth?: number;
};

const SPRING = { damping: 20, stiffness: 200 };

export function SwipeAction({ children, rightActions = [], actionWidth = 72 }: SwipeActionProps) {
  const t = useTheme();
  const translateX = useSharedValue(0);
  const totalWidth = rightActions.length * actionWidth;

  const triggerHaptic = () => haptic.selection();

  const pan = Gesture.Pan()
    .activeOffsetX([-10, 10])
    .onUpdate((e) => {
      const clamp = Math.max(-totalWidth, Math.min(0, e.translationX));
      translateX.value = clamp;
    })
    .onEnd(() => {
      const open = translateX.value < -totalWidth / 2;
      translateX.value = withSpring(open ? -totalWidth : 0, SPRING);
      if (open) runOnJS(triggerHaptic)();
    });

  const animStyle = useAnimatedStyle(() => ({
    transform: [{ translateX: translateX.value }],
  }));

  const actionsStyle = useAnimatedStyle(() => ({
    width: -translateX.value,
  }));

  return (
    <View style={styles.wrapper}>
      <Animated.View style={[styles.actionsContainer, actionsStyle]}>
        {rightActions.map((action, i) => (
          <Pressable
            key={i}
            onPress={() => {
              translateX.value = withSpring(0, SPRING);
              action.onPress();
            }}
            style={[styles.action, { backgroundColor: action.color, width: actionWidth }]}
          >
            <Txt variant="caption" weight="700" style={{ color: "#fff" }}>
              {action.label}
            </Txt>
          </Pressable>
        ))}
      </Animated.View>
      <GestureDetector gesture={pan}>
        <Animated.View style={[styles.content, animStyle]}>
          {children}
        </Animated.View>
      </GestureDetector>
    </View>
  );
}

const styles = StyleSheet.create({
  wrapper: { overflow: "hidden" },
  content: { zIndex: 1 },
  actionsContainer: {
    position: "absolute",
    right: 0,
    top: 0,
    bottom: 0,
    flexDirection: "row",
    justifyContent: "flex-end",
    overflow: "hidden",
  },
  action: {
    justifyContent: "center",
    alignItems: "center",
    height: "100%",
  },
});
