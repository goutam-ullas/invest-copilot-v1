import React, { forwardRef, useCallback, useMemo } from "react";
import { View, Pressable, StyleSheet } from "react-native";
import GorhomBottomSheet, {
  BottomSheetBackdrop,
  BottomSheetScrollView,
  type BottomSheetProps as GorhomProps,
} from "@gorhom/bottom-sheet";
import { radius, space } from "@dawo/tokens";
import { useTheme } from "../theme/ThemeProvider";
import { Txt } from "./primitives";

type BottomSheetProps = {
  children: React.ReactNode;
  title?: string;
  snapPoints?: (string | number)[];
  onClose?: () => void;
  scrollable?: boolean;
} & Partial<GorhomProps>;

export const BottomSheet = forwardRef<GorhomBottomSheet, BottomSheetProps>(
  function BottomSheet({ children, title, snapPoints, onClose, scrollable = true, ...rest }, ref) {
    const t = useTheme();
    const snaps = useMemo(() => snapPoints ?? ["50%", "85%"], [snapPoints]);

    const renderBackdrop = useCallback(
      (props: any) => (
        <BottomSheetBackdrop {...props} disappearsOnIndex={-1} appearsOnIndex={0} opacity={0.5} />
      ),
      [],
    );

    const Wrapper = scrollable ? BottomSheetScrollView : View;

    return (
      <GorhomBottomSheet
        ref={ref}
        index={-1}
        snapPoints={snaps}
        enablePanDownToClose
        onClose={onClose}
        backdropComponent={renderBackdrop}
        handleIndicatorStyle={{ backgroundColor: t.muted }}
        backgroundStyle={{
          backgroundColor: t.card,
          borderTopLeftRadius: radius.lg,
          borderTopRightRadius: radius.lg,
        }}
        {...rest}
      >
        {title ? (
          <View style={{ paddingHorizontal: space.lg, paddingBottom: space.sm }}>
            <Txt variant="subtitle" weight="700">{title}</Txt>
          </View>
        ) : null}
        <Wrapper style={scrollable ? { paddingHorizontal: space.lg, paddingBottom: space.xxl } : { paddingHorizontal: space.lg, paddingBottom: space.xxl, flex: 1 }}>
          {children}
        </Wrapper>
      </GorhomBottomSheet>
    );
  },
);

export { GorhomBottomSheet as BottomSheetRef };
