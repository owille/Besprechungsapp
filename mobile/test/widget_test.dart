import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:meetingupdate_ai/main.dart';

void main() {
  testWidgets('Besprechungsstart zeigt Dokumentenupload und Aufnahme', (tester) async {
    await tester.pumpWidget(const MeetingUpdateApp());
    expect(find.text('MeetingUpdate AI'), findsOneWidget);
    expect(find.text('Neues Protokoll oder Folgebesprechung'), findsOneWidget);
    expect(find.byIcon(Icons.mic), findsWidgets);
  });
}
