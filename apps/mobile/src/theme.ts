import { useEffect, useState } from 'react';
import { AccessibilityInfo, Platform, useColorScheme } from 'react-native';
import {
  sellerLight,
  sellerDark,
  motion,
  radius,
  spacing,
  touchTarget,
  typography,
  type ColorTokens,
} from '@onbusiness/design-tokens';

export interface Theme {
  dark: boolean;
  colors: ColorTokens;
  spacing: typeof spacing;
  radius: typeof radius;
  type: typeof typography;
  motion: typeof motion;
  minTouch: number;
}

export function useTheme(): Theme {
  const scheme = useColorScheme();
  const dark = scheme === 'dark';
  return {
    dark,
    colors: dark ? sellerDark : sellerLight,
    spacing,
    radius,
    type: typography,
    motion,
    minTouch: Platform.OS === 'ios' ? touchTarget.ios : touchTarget.android,
  };
}

let lastKnownReducedMotion = false;

export function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(lastKnownReducedMotion);
  useEffect(() => {
    let mounted = true;
    const update = (value: boolean) => {
      lastKnownReducedMotion = value;
      if (mounted) setReduced(value);
    };
    void AccessibilityInfo.isReduceMotionEnabled().then(update);
    const sub = AccessibilityInfo.addEventListener('reduceMotionChanged', update);
    return () => {
      mounted = false;
      sub.remove();
    };
  }, []);
  return reduced;
}
