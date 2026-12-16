import { productColors } from '@onbusiness/design-tokens';
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import {
  Animated,
  Image,
  Platform,
  Pressable,
  ScrollView,
  View,
  useWindowDimensions,
} from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import { picks } from '../products';
import { useReducedMotion, useTheme } from '../theme';
import { AppButton, AppText } from './ui';
import { SellerBrand } from './SellerBrand';

export const Counts = createContext<Record<string, number>>({});
export function Count({ names }: { names: string[] }) {
  const totals = useContext(Counts);
  const n = names.reduce((s, k) => s + (totals[k] ?? 0), 0);
  if (!names.some((k) => totals[k] !== undefined)) return null;
  return (
    <AppText
      style={{ fontSize: 13, lineHeight: 16, color: productColors.groupText, letterSpacing: -0.2 }}
    >
      {n.toLocaleString('en-IN')} {n === 1 ? 'tender' : 'tenders'}
    </AppText>
  );
}
export function Rise({
  children,
  delay = 0,
  distance = 14,
}: {
  children: ReactNode;
  delay?: number;
  distance?: number;
}) {
  const reduce = useReducedMotion();
  const value = useRef(new Animated.Value(1)).current;
  useEffect(() => {
    if (reduce) {
      value.setValue(1);
      return;
    }
    value.setValue(0);
    const a = Animated.timing(value, {
      toValue: 1,
      duration: 420,
      delay,
      useNativeDriver: Platform.OS !== 'web',
    });
    a.start();
    return () => a.stop();
  }, [value, reduce, delay]);
  return (
    <Animated.View
      style={{
        opacity: value.interpolate({ inputRange: [0, 1], outputRange: [0.3, 1] }),
        transform: [
          { translateY: value.interpolate({ inputRange: [0, 1], outputRange: [distance, 0] }) },
        ],
      }}
    >
      {children}
    </Animated.View>
  );
}
const columns = [
  [8, 5, 31, 24, 14],
  [0, 3, 15, 25, 27],
  [12, 2, 7, 11, 26],
  [17, 4, 6, 16, 29],
  [9, 10, 1, 22, 21],
];
export function Welcome({ start, skip }: { start: () => void; skip: () => void }) {
  const { width, height } = useWindowDimensions();
  const w = Math.min(width, 520),
    small = height < 730 || width < 360;
  const size = small ? 32 : Math.min(42, w * 0.098);
  const { colors } = useTheme();
  return (
    <ScrollView
      testID="welcome"
      bounces={false}
      contentContainerStyle={{ flexGrow: 1, alignSelf: 'center', width: '100%', maxWidth: 520 }}
    >
      <View
        accessible={false}
        importantForAccessibility="no-hide-descendants"
        accessibilityElementsHidden
        style={{ flex: 1, minHeight: 230, overflow: 'hidden' }}
      >
        <View
          style={{
            position: 'absolute',
            left: -0.195 * w,
            top: '-29%',
            height: '158%',
            width: '139%',
            flexDirection: 'row',
            alignItems: 'center',
            gap: w * 0.0225,
            transform: [{ rotate: '-12deg' }],
          }}
        >
          {columns.map((col, i) => (
            <Rise key={i} delay={45 * i} distance={i % 2 ? 42 : -42}>
              <View
                style={{
                  width: w * 0.26,
                  gap: w * 0.0225,
                  transform: [{ translateY: (i === 2 ? 0.01 : i % 2 ? -0.07 : 0.06) * w }],
                }}
              >
                {col.map((id, k) => (
                  <View
                    key={id}
                    style={{
                      height: w * (k % 2 ? 0.36 : 0.3),
                      borderRadius: w * 0.05,
                      overflow: 'hidden',
                      backgroundColor: picks[id]!.color,
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  >
                    <Image
                      resizeMode="contain"
                      source={picks[id]!.image}
                      style={{
                        width: '86%',
                        height: '84%',
                        transform: [{ rotate: k % 2 ? '15deg' : '6deg' }],
                      }}
                    />
                  </View>
                ))}
              </View>
            </Rise>
          ))}
        </View>
        <Image
          source={require('../../assets/supply/fade.png')}
          resizeMode="stretch"
          style={{
            position: 'absolute',
            width: '100%',
            height: '24%',
            bottom: 0,
            tintColor: colors.background,
          }}
        />
      </View>
      <View
        style={{ paddingHorizontal: 20, paddingTop: 5, paddingBottom: 6, alignItems: 'center' }}
      >
        <SellerBrand compact={small} />
        <Rise delay={130}>
          <AppText
            accessibilityRole="header"
            style={{
              fontSize: size,
              lineHeight: size * 1.1,
              letterSpacing: -size * 0.055,
              fontWeight: '700',
              textAlign: 'center',
              marginTop: small ? 8 : 16,
            }}
          >
            Find GeM bids{'\n'}
            <AppText
              style={{
                fontSize: size,
                lineHeight: size * 1.1,
                fontWeight: '700',
                letterSpacing: -size * 0.055,
                color: colors.primary,
              }}
            >
              for what you sell.
            </AppText>
          </AppText>
        </Rise>
        <AppText
          tone="secondary"
          style={{
            fontSize: small ? 15 : 16,
            lineHeight: 22,
            textAlign: 'center',
            maxWidth: 336,
            marginTop: 10,
            marginBottom: small ? 14 : 23,
          }}
        >
          Pick your products. Compare bid requirements with your business limits.
        </AppText>
        <View style={{ width: '100%' }}>
          <AppButton
            testID="choose-products"
            label="Choose my products"
            onPress={start}
            kind="ink"
            icon="arrow-forward"
          />
          <AppButton
            testID="supply-skip"
            label="Skip to search"
            kind="ghost"
            onPress={skip}
            style={{ marginTop: 4 }}
          />
        </View>
      </View>
    </ScrollView>
  );
}

const groups = [
  ['Office tech', [0, 6, 4, 9, 12]],
  ['Power & light', [1, 15, 18, 17, 20, 27]],
  ['Workspaces', [3, 26, 24, 28, 21]],
  ['On the move', [2, 8, 29]],
  ['Electronics', [7, 25, 23, 31, 13, 14]],
  ['Water & air', [5, 11, 30]],
  ['Site services', [16, 22, 10, 19]],
] as const;
export function Collections({ search }: { search: (s: string) => void }) {
  const { colors } = useTheme();
  const [expanded, setExpanded] = useState<number | null>(null);
  const all = expanded === -1;
  const label =
    expanded == null ? 'Browse by category' : all ? 'All products' : groups[expanded]![0];
  return (
    <View style={{ gap: 12, marginTop: 16 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 5 }}>
        <AppText
          style={{ flex: 1, fontWeight: '700', fontSize: 21, lineHeight: 26, letterSpacing: -0.8 }}
        >
          {label}
        </AppText>
        <Pressable
          accessibilityRole="button"
          onPress={() => setExpanded(expanded === null ? -1 : null)}
          style={{ minHeight: 44, justifyContent: 'center' }}
        >
          <AppText variant="label" tone="accent">
            {expanded === null ? 'See all 32  →' : 'Back'}
          </AppText>
        </Pressable>
      </View>
      {expanded == null ? (
        <View
          style={{
            flexDirection: 'row',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            rowGap: 12,
          }}
        >
          {groups.slice(0, 4).map(([name, ids], i) => (
            <Pressable
              key={name}
              accessibilityRole="button"
              accessibilityLabel={name}
              onPress={() => setExpanded(i)}
              style={({ pressed }) => ({
                backgroundColor: picks[ids[0]]!.color,
                opacity: pressed ? 0.76 : 1,
                borderRadius: 23,
                width: '48.4%',
                height: 170,
                overflow: 'hidden',
                padding: 15,
              })}
            >
              <AppText
                style={{
                  fontWeight: '600',
                  color: productColors.ink,
                  letterSpacing: -0.55,
                  fontSize: 18,
                }}
              >
                {name}
              </AppText>
              <Count names={ids.map((id) => picks[id]!.name)} />
              {ids.slice(0, 3).map((id, j) => (
                <Image
                  key={id}
                  source={picks[id]!.image}
                  resizeMode="contain"
                  style={{
                    position: 'absolute',
                    bottom: j === 2 ? -11 : 6,
                    left: ['-4%', '45%', '20%'][j] as `${number}%`,
                    width: '63%',
                    height: 95,
                    transform: [{ rotate: ['-8deg', '9deg', '-4deg'][j] }],
                  }}
                />
              ))}
              <View
                style={{
                  position: 'absolute',
                  bottom: 11,
                  right: 10,
                  backgroundColor: 'white',
                  padding: 5,
                  borderRadius: 20,
                }}
              >
                <Ionicons
                  name="arrow-forward"
                  size={19}
                  style={{ transform: [{ rotate: '-45deg' }] }}
                />
              </View>
            </Pressable>
          ))}
        </View>
      ) : (
        <View>
          {(all ? picks : groups[expanded]![1].map((id) => picks[id]!)).map((p) => (
            <Pressable
              key={p.name}
              accessibilityRole="button"
              accessibilityLabel={'Search ' + p.name}
              onPress={() => search(p.name)}
              style={{
                flexDirection: 'row',
                gap: 12,
                borderBottomWidth: 1,
                borderColor: colors.border,
                alignItems: 'center',
                paddingVertical: 9,
              }}
            >
              <Image
                source={p.image}
                resizeMode="contain"
                style={{ width: 56, height: 54, backgroundColor: p.color, borderRadius: 14 }}
              />
              <AppText style={{ flex: 1, fontWeight: '600' }}>{p.name}</AppText>
              <Ionicons name="arrow-forward" color={colors.primary} size={20} />
            </Pressable>
          ))}
        </View>
      )}
    </View>
  );
}
