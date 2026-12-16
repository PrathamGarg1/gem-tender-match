import { useCallback, useRef, useState } from 'react';
import {
  Alert,
  AppState,
  Image,
  Linking,
  Pressable,
  Text,
  View,
  useWindowDimensions,
} from 'react-native';
import { useFocusEffect } from 'expo-router';
import Ionicons from '@expo/vector-icons/Ionicons';
import { productColors, sellerLight } from '@onbusiness/design-tokens';
import { config } from '../config';
import { offerDeadline } from '../storage';
import { timeLeft } from '../offer';

const ink = sellerLight.brand;

export function LifetimeOffer({ successfulQuery }: { successfulQuery?: string }) {
  const counted = useRef<string | null>(null);
  const [timer, setTimer] = useState<string | null>(null);
  const deadline = useRef<number | null>(null);
  const { width, fontScale } = useWindowDimensions();
  const page = config.lifetimePage;
  useFocusEffect(
    useCallback(() => {
      if (!page) return;
      let active = true;
      let clock: ReturnType<typeof setInterval> | undefined;
      const count = !!successfulQuery && successfulQuery !== counted.current;
      if (count) counted.current = successfulQuery;
      function refresh() {
        if (!active) return;
        const value = timeLeft(deadline.current, Date.now());
        setTimer(value);
        if (!value && clock) clearInterval(clock);
        return value;
      }
      void offerDeadline(count)
        .then((end) => {
          if (!active) return;
          deadline.current = end;
          if (refresh()) clock = setInterval(refresh, 1000);
        })
        .catch(() => {
          if (active) setTimer(null);
        });
      const sub = AppState.addEventListener('change', (status) => {
        if (status === 'active') refresh();
      });
      return () => {
        active = false;
        clearInterval(clock);
        sub.remove();
      };
    }, [page, successfulQuery]),
  );
  if (!page || !timer) return null;
  const compact = width / fontScale < 356;
  return (
    <Pressable
      testID="lifetime-offer"
      accessibilityRole="link"
      accessibilityLabel={`Lifetime access. Unlimited queries. ₹99 instead of ₹999. Offer ends in ${timer}. Open Razorpay.`}
      onPress={() => {
        if (!timeLeft(deadline.current, Date.now())) return setTimer(null);
        void Linking.openURL(page).catch(() =>
          Alert.alert('Could not open Razorpay', 'Check your connection and try again.'),
        );
      }}
      style={({ pressed }) => ({
        minHeight: 48,
        backgroundColor: productColors.sun,
        flexDirection: 'row',
        alignItems: 'center',
        justifyContent: 'center',
        paddingHorizontal: compact ? 8 : 14,
        paddingVertical: 5,
        gap: compact ? 6 : 10,
        opacity: pressed ? 0.8 : 1,
      })}
    >
      {!compact && (
        <Image
          source={require('../../assets/supply/token.webp')}
          style={{ width: 34, height: 34 }}
          accessible={false}
        />
      )}
      <View style={{ flex: 1, maxWidth: 330 }}>
        <Text style={{ color: ink, fontWeight: '800', fontSize: 15 }}>Lifetime access</Text>
        <Text style={{ color: ink, fontSize: 12 }}>Unlimited queries</Text>
      </View>
      <View style={{ alignItems: 'center' }}>
        <Text style={{ color: ink, fontSize: 12, textDecorationLine: 'line-through' }}>₹999</Text>
        <Text style={{ color: ink, fontWeight: '800', fontSize: 17 }}>₹99</Text>
      </View>
      <View
        style={{
          flexDirection: 'row',
          alignItems: 'center',
          paddingHorizontal: 8,
          paddingVertical: 6,
          gap: 4,
          borderRadius: 10,
          backgroundColor: ink,
        }}
      >
        <Text
          style={{
            fontSize: 14,
            color: sellerLight.onPrimary,
            fontVariant: ['tabular-nums'],
            fontWeight: '700',
          }}
        >
          {timer}
        </Text>
        <Ionicons name="chevron-forward" size={14} color={sellerLight.onPrimary} />
      </View>
    </Pressable>
  );
}
