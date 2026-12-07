import 'dart:convert';
import 'dart:io';

import 'package:file_selector/file_selector.dart';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:path_provider/path_provider.dart';
import 'package:record/record.dart';
import 'package:share_plus/share_plus.dart';

void main() => runApp(const MeetingUpdateApp());

class MeetingUpdateApp extends StatelessWidget {
  const MeetingUpdateApp({super.key});

  @override
  Widget build(BuildContext context) => MaterialApp(
        debugShowCheckedModeBanner: false,
        title: 'MeetingUpdate AI',
        theme: ThemeData(
          useMaterial3: true,
          colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xFF176B69)),
          scaffoldBackgroundColor: const Color(0xFFF6F8F7),
          inputDecorationTheme: const InputDecorationTheme(border: OutlineInputBorder()),
        ),
        home: const MeetingHome(),
      );
}

class MeetingHome extends StatefulWidget {
  const MeetingHome({super.key});

  @override
  State<MeetingHome> createState() => _MeetingHomeState();
}

class _MeetingHomeState extends State<MeetingHome> {
  final AudioRecorder _recorder = AudioRecorder();
  final TextEditingController _server = TextEditingController(text: 'http://10.0.2.2:8000');
  final TextEditingController _manualTranscript = TextEditingController();
  final TextEditingController _summary = TextEditingController();
  final TextEditingController _date = TextEditingController();
  String? _documentPath;
  String? _audioPath;
  String _documentName = '';
  String _audioName = '';
  String _message = 'Bereit für eine neue Besprechung.';
  String _mode = 'Neu';
  bool _recordConsent = false;
  bool _cloudConsent = false;
  bool _isRecording = false;
  bool _busy = false;
  int _tab = 0;
  Map<String, dynamic>? _draft;
  List<Map<String, dynamic>> _tasks = [];
  List<String> _decisions = [];
  Map<String, String> _fields = {};
  List<File> _previous = [];

  @override
  void initState() {
    super.initState();
    _loadSaved();
  }

  @override
  void dispose() {
    _recorder.dispose();
    _server.dispose();
    _manualTranscript.dispose();
    _summary.dispose();
    _date.dispose();
    super.dispose();
  }

  Future<Directory> _outputDirectory() async {
    final root = await getApplicationDocumentsDirectory();
    final folder = Directory('${root.path}/Besprechungsprotokolle');
    if (!await folder.exists()) await folder.create(recursive: true);
    return folder;
  }

  Future<void> _loadSaved() async {
    try {
      final folder = await _outputDirectory();
      final files = folder.listSync().whereType<File>().toList()
        ..sort((a, b) => b.statSync().modified.compareTo(a.statSync().modified));
      if (mounted) setState(() => _previous = files);
    } catch (e) {
      _notify('Archiv konnte nicht gelesen werden: $e');
    }
  }

  void _notify(String value) {
    if (mounted) setState(() => _message = value);
  }

  Future<void> _selectFile({required bool document}) async {
    try {
      final selected = await openFile(acceptedTypeGroups: [
        if (document)
          const XTypeGroup(
            label: 'Word-Dokumente',
            extensions: ['doc', 'docx'],
            uniformTypeIdentifiers: [
              'com.microsoft.word.doc',
              'org.openxmlformats.wordprocessingml.document',
            ],
          )
        else
          const XTypeGroup(
            label: 'Aufnahmen',
            extensions: ['m4a', 'mp3', 'mp4', 'wav', 'webm', 'ogg'],
            uniformTypeIdentifiers: ['public.audio', 'public.movie'],
          ),
      ]);
      if (selected == null || !mounted) return;
      if (selected.path.isEmpty) throw StateError('Datei ist auf diesem Gerät nicht lesbar.');
      setState(() {
        if (document) {
          _documentPath = selected.path;
          _documentName = selected.name;
          _draft = null;
        } else {
          _audioPath = selected.path;
          _audioName = selected.name;
        }
      });
    } catch (e) {
      _notify('Dateiauswahl fehlgeschlagen: $e');
    }
  }

  Future<void> _toggleRecording() async {
    if (_isRecording) {
      try {
        final path = await _recorder.stop();
        if (path == null) throw StateError('Keine Aufnahme gespeichert.');
        setState(() {
          _isRecording = false;
          _audioPath = path;
          _audioName = path.split(Platform.pathSeparator).last;
        });
        _notify('Aufnahme gespeichert. Du kannst nun das Protokoll erstellen.');
      } catch (e) {
        _notify('Aufnahme konnte nicht beendet werden: $e');
      }
      return;
    }
    if (!_recordConsent) {
      _notify('Vor der Aufnahme müssen alle Gesprächsteilnehmenden zustimmen.');
      return;
    }
    try {
      if (!await _recorder.hasPermission()) throw StateError('Mikrofonberechtigung fehlt.');
      final root = await getTemporaryDirectory();
      final path = '${root.path}/besprechung_${DateTime.now().millisecondsSinceEpoch}.m4a';
      await _recorder.start(const RecordConfig(encoder: AudioEncoder.aacLc), path: path);
      if (mounted) setState(() => _isRecording = true);
      _notify('Aufnahme läuft – App bitte im Vordergrund lassen.');
    } catch (e) {
      _notify('Aufnahme fehlgeschlagen: $e');
    }
  }

  String get _baseUrl => _server.text.trim().replaceAll(RegExp(r'/+$'), '');

  String _errorFrom(http.Response response) {
    try {
      final json = jsonDecode(utf8.decode(response.bodyBytes));
      return '${response.statusCode}: ${json['detail'] ?? json}';
    } catch (_) {
      return 'HTTP ${response.statusCode}: ${response.body.substring(0, response.body.length > 200 ? 200 : response.body.length)}';
    }
  }

  Future<void> _createDraft() async {
    if (_isRecording) return _notify('Aufnahme zuerst stoppen.');
    if (_documentPath == null) return _notify('Bitte zuerst eine Word-Datei wählen.');
    if (_audioPath == null && _manualTranscript.text.trim().isEmpty) {
      return _notify('Eine Aufnahme, Audiodatei oder ein Transkript ist erforderlich.');
    }
    if (!_cloudConsent) return _notify('Der externen KI-Verarbeitung muss ausdrücklich zugestimmt werden.');
    if (!(_baseUrl.startsWith('https://') || _baseUrl.startsWith('http://10.0.2.2:') || _baseUrl.startsWith('http://127.0.0.1:'))) {
      return _notify('Nur HTTPS-Server oder lokale Entwicklungsadresse verwenden.');
    }
    setState(() => _busy = true);
    _notify('Audio und Dokument werden ausgewertet …');
    try {
      final request = http.MultipartRequest('POST', Uri.parse('$_baseUrl/api/draft'));
      request.fields['consent'] = 'true';
      request.fields['transcript_text'] = _manualTranscript.text;
      request.files.add(await http.MultipartFile.fromPath('document', _documentPath!));
      if (_audioPath != null) request.files.add(await http.MultipartFile.fromPath('audio', _audioPath!));
      final streamed = await request.send().timeout(const Duration(minutes: 5));
      final response = await http.Response.fromStream(streamed);
      if (response.statusCode != 200) throw StateError(_errorFrom(response));
      final value = jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
      if (!mounted) return;
      setState(() {
        _draft = value;
        _summary.text = (value['summary'] ?? '').toString();
        _tasks = (value['tasks'] as List? ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
        _decisions = (value['decisions'] as List? ?? []).map((e) => e.toString()).toList();
        _fields = (value['fields'] as Map? ?? {}).map((k, v) => MapEntry(k.toString(), v.toString()));
      });
      _notify('Entwurf erstellt. Bitte Inhalte sorgfältig kontrollieren und dann exportieren.');
    } catch (e) {
      _notify('Auswertung fehlgeschlagen: $e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _export(String format) async {
    if (_documentPath == null || _draft == null) return;
    setState(() => _busy = true);
    _notify('Dokument wird erstellt …');
    try {
      final revised = Map<String, dynamic>.from(_draft!);
      revised['summary'] = _summary.text.trim();
      revised['tasks'] = _tasks;
      revised['decisions'] = _decisions;
      revised['fields'] = _fields;
      final request = http.MultipartRequest('POST', Uri.parse('$_baseUrl/api/render'));
      request.fields['draft_json'] = jsonEncode(revised);
      request.fields['output_format'] = format;
      request.fields['meeting_date'] = _date.text.trim();
      request.files.add(await http.MultipartFile.fromPath('document', _documentPath!));
      final streamed = await request.send().timeout(const Duration(minutes: 3));
      final response = await http.Response.fromStream(streamed);
      if (response.statusCode != 200) throw StateError(_errorFrom(response));
      final folder = await _outputDirectory();
      final output = File('${folder.path}/Protokoll_${DateTime.now().millisecondsSinceEpoch}.$format');
      await output.writeAsBytes(response.bodyBytes, flush: true);
      await _loadSaved();
      _notify('Gespeichert: ${output.path}');
      await Share.shareXFiles([XFile(output.path)], text: 'Besprechungsprotokoll');
    } catch (e) {
      _notify('Export fehlgeschlagen: $e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _usePrevious(File file) {
    if (!file.path.toLowerCase().endsWith('.docx')) {
      return _notify('Als Folgebesprechung bitte eine gespeicherte DOCX-Datei verwenden.');
    }
    setState(() {
      _tab = 0;
      _mode = 'Folgebesprechung';
      _documentPath = file.path;
      _documentName = file.path.split(Platform.pathSeparator).last;
      _audioPath = null;
      _audioName = '';
      _draft = null;
      _tasks = [];
      _decisions = [];
      _fields = {};
      _manualTranscript.clear();
    });
    _notify('Vorheriges Protokoll geladen. Neue Audioaufnahme auswählen oder aufnehmen.');
  }

  Widget _panel({required String title, required Widget child}) => Card(
        margin: const EdgeInsets.symmetric(vertical: 7),
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(title, style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 12), child,
          ]),
        ),
      );

  Widget _compose() => ListView(padding: const EdgeInsets.all(16), children: [
        const Text('Neues Protokoll oder Folgebesprechung', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 20)),
        const SizedBox(height: 8),
        SegmentedButton<String>(
          segments: const [ButtonSegment(value: 'Neu', label: Text('Neu')), ButtonSegment(value: 'Folgebesprechung', label: Text('Folgebesprechung'))],
          selected: {_mode},
          onSelectionChanged: (value) => setState(() => _mode = value.first),
        ),
        _panel(title: '1. Word-Dokument', child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(_documentName.isEmpty ? 'Keine Vorlage gewählt' : _documentName),
          const SizedBox(height: 8),
          OutlinedButton.icon(onPressed: _busy ? null : () => _selectFile(document: true), icon: const Icon(Icons.upload_file), label: const Text('DOC/DOCX auswählen')),
          if (_mode == 'Folgebesprechung') const Text('Du kannst das alte Protokoll hier hochladen oder aus dem Verlauf übernehmen.'),
        ])),
        _panel(title: '2. Besprechung aufnehmen oder hochladen', child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(_audioName.isEmpty ? 'Keine Audiodatei gewählt' : _audioName),
          CheckboxListTile(
            contentPadding: EdgeInsets.zero, value: _recordConsent,
            onChanged: (v) => setState(() => _recordConsent = v ?? false),
            title: const Text('Alle Gesprächsteilnehmenden haben der Aufnahme zugestimmt.'),
          ),
          Wrap(spacing: 8, runSpacing: 8, children: [
            FilledButton.icon(
              onPressed: _busy ? null : _toggleRecording,
              icon: Icon(_isRecording ? Icons.stop_circle : Icons.mic),
              label: Text(_isRecording ? 'Aufnahme stoppen' : 'Aufnahme starten'),
            ),
            OutlinedButton.icon(onPressed: _busy || _isRecording ? null : () => _selectFile(document: false), icon: const Icon(Icons.audio_file), label: const Text('Audio importieren')),
          ]),
          const SizedBox(height: 14),
          TextField(
            controller: _manualTranscript, minLines: 2, maxLines: 5,
            decoration: const InputDecoration(labelText: 'Alternativ: vorhandenes Transkript', hintText: 'Gesprächstext hier einfügen'),
          ),
          const SizedBox(height: 8),
          const Text('Hinweis: Aufnahme nur im Vordergrund getestet/konzipiert. Keine heimlichen Aufnahmen.'),
        ])),
        _panel(title: '3. KI-Auswertung', child: Column(children: [
          CheckboxListTile(
            contentPadding: EdgeInsets.zero, value: _cloudConsent,
            onChanged: (v) => setState(() => _cloudConsent = v ?? false),
            title: const Text('Ich stimme der Übertragung von Dokument und Gesprächsinhalten an den konfigurierten KI-Dienst zu.'),
            subtitle: const Text('Nur nutzen, wenn du diese Daten rechtmäßig übermitteln darfst.'),
          ),
          SizedBox(width: double.infinity, child: FilledButton.icon(
            onPressed: _busy ? null : _createDraft,
            icon: const Icon(Icons.auto_awesome), label: const Text('Protokollentwurf erstellen'),
          )),
        ])),
        if (_draft != null) _review(),
        if (_busy) const Padding(padding: EdgeInsets.all(12), child: Center(child: CircularProgressIndicator())),
        const SizedBox(height: 16),
      ]);

  Widget _review() => _panel(title: '4. Entwurf prüfen und freigeben', child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        TextField(controller: _summary, maxLines: 6, decoration: const InputDecoration(labelText: 'Zusammenfassung – bearbeitbar')),
        const SizedBox(height: 12),
        if (_fields.isNotEmpty) ...[
          const Text('Ausgefüllte Formularfelder', style: TextStyle(fontWeight: FontWeight.w600)),
          ..._fields.keys.map((key) => Padding(
            padding: const EdgeInsets.only(top: 8),
            child: TextFormField(
              key: ValueKey('field-$key'), initialValue: _fields[key],
              decoration: InputDecoration(labelText: key),
              onChanged: (v) => _fields[key] = v,
            ),
          )),
          const SizedBox(height: 12),
        ],
        if (_decisions.isNotEmpty) ...[
          const Text('Beschlüsse (überprüfbar)', style: TextStyle(fontWeight: FontWeight.w600)),
          ..._decisions.asMap().entries.map((entry) => Padding(
            padding: const EdgeInsets.only(top: 8),
            child: TextFormField(
              key: ValueKey('decision-${entry.key}'), initialValue: entry.value,
              maxLines: null,
              onChanged: (v) => _decisions[entry.key] = v,
            ),
          )),
          const SizedBox(height: 12),
        ],
        Text('Aufgaben (${_tasks.length})', style: const TextStyle(fontWeight: FontWeight.w600)),
        ..._tasks.asMap().entries.map((entry) {
          final idx = entry.key;
          final task = entry.value;
          return Card(
            color: const Color(0xFFF0F6F4),
            child: Padding(padding: const EdgeInsets.all(10), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              TextFormField(
                key: ValueKey('${task['id']}-$idx'), initialValue: '${task['title'] ?? ''}',
                decoration: const InputDecoration(labelText: 'Aufgabe'),
                onChanged: (value) => task['title'] = value,
              ),
              const SizedBox(height: 8),
              DropdownButtonFormField<String>(
                value: ['offen', 'in Arbeit', 'erledigt'].contains(task['status']) ? task['status'] as String : 'offen',
                decoration: const InputDecoration(labelText: 'Status (manuell prüfbar)'),
                items: const [DropdownMenuItem(value: 'offen', child: Text('Offen')),
                  DropdownMenuItem(value: 'in Arbeit', child: Text('In Arbeit')),
                  DropdownMenuItem(value: 'erledigt', child: Text('Erledigt'))],
                onChanged: (status) => setState(() => task['status'] = status),
              ),
              const SizedBox(height: 8),
              TextFormField(
                key: ValueKey('owner-$idx-${task['id']}'), initialValue: '${task['owner'] ?? ''}',
                decoration: const InputDecoration(labelText: 'Zuständig'),
                onChanged: (value) => task['owner'] = value,
              ),
              const SizedBox(height: 8),
              TextFormField(
                key: ValueKey('deadline-$idx-${task['id']}'), initialValue: '${task['deadline'] ?? ''}',
                decoration: const InputDecoration(labelText: 'Frist'),
                onChanged: (value) => task['deadline'] = value,
              ),
              const SizedBox(height: 8),
              TextFormField(
                key: ValueKey('note-$idx-${task['id']}'), initialValue: '${task['note'] ?? ''}',
                decoration: const InputDecoration(labelText: 'Notiz'),
                onChanged: (value) => task['note'] = value,
              ),
            ])),
          );
        }),
        TextButton.icon(onPressed: () => setState(() => _tasks.add({
          'id': 'M-${DateTime.now().millisecondsSinceEpoch}', 'title': 'Neue Aufgabe',
          'status': 'offen', 'owner': '', 'deadline': '', 'note': ''
        })), icon: const Icon(Icons.add), label: const Text('Aufgabe manuell ergänzen')),
        const SizedBox(height: 12),
        TextField(controller: _date, decoration: const InputDecoration(labelText: 'Besprechungsdatum (optional)')),
        const SizedBox(height: 12),
        Wrap(spacing: 10, runSpacing: 10, children: [
          FilledButton.icon(onPressed: _busy ? null : () => _export('docx'), icon: const Icon(Icons.description), label: const Text('Word speichern')),
          OutlinedButton.icon(onPressed: _busy ? null : () => _export('pdf'), icon: const Icon(Icons.picture_as_pdf), label: const Text('PDF speichern')),
        ]),
        const SizedBox(height: 6),
        const Text('Bitte auch alle Beschlüsse und Aufgaben prüfen. Export ergänzt einen neuen Abschnitt und erhält frühere Versionen im Dokument.'),
        if ((_draft?['warnings'] as List?)?.isNotEmpty ?? false)
          ...(_draft!['warnings'] as List).map((w) => Text('Warnung: $w', style: const TextStyle(color: Colors.deepOrange))),
      ]));

  Widget _history() => ListView(padding: const EdgeInsets.all(16), children: [
        Text('Gespeicherte Dokumente', style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 12),
        if (_previous.isEmpty) const Text('Noch keine gespeicherten Protokolle.'),
        ..._previous.map((file) => Card(child: ListTile(
          title: Text(file.path.split(Platform.pathSeparator).last),
          subtitle: Text('Geändert: ${file.statSync().modified.toLocal()}'),
          leading: Icon(file.path.endsWith('.pdf') ? Icons.picture_as_pdf : Icons.description),
          onTap: () => Share.shareXFiles([XFile(file.path)]),
          trailing: file.path.endsWith('.docx')
              ? IconButton(tooltip: 'Als Folgebesprechung verwenden', icon: const Icon(Icons.playlist_add), onPressed: () => _usePrevious(file))
              : null,
        ))),
      ]);

  Widget _settings() => ListView(padding: const EdgeInsets.all(16), children: [
        Text('Server & Datenschutz', style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 16),
        TextField(controller: _server, keyboardType: TextInputType.url,
          decoration: const InputDecoration(labelText: 'Backend-Adresse (HTTPS empfohlen)', hintText: 'https://dein-server.example')),
        const SizedBox(height: 16),
        const Text('Der KI-Schlüssel gehört ausschließlich auf den Backend-Server und niemals in die App.'),
        const SizedBox(height: 8),
        const Text('Entwicklungsadresse 10.0.2.2 funktioniert nur im Android-Emulator. Auf einem echten Gerät benötigst du einen erreichbaren HTTPS-Server.'),
        const SizedBox(height: 8),
        const Text('MVP: Dateien werden im privaten App-Dokumentenordner gespeichert; zusätzliche Verschlüsselung, Benutzerkonten und Rollenrechte sind noch nicht eingebaut.'),
      ]);

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('MeetingUpdate AI'), centerTitle: false),
        body: SafeArea(child: Column(children: [
          Expanded(child: switch (_tab) { 0 => _compose(), 1 => _history(), _ => _settings() }),
          if (_message.isNotEmpty)
            Container(
              width: double.infinity, padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 9),
              color: const Color(0xFFE6EFEC),
              child: Text(_message, maxLines: 3, overflow: TextOverflow.ellipsis),
            ),
        ])),
        bottomNavigationBar: NavigationBar(
          selectedIndex: _tab,
          onDestinationSelected: (value) => setState(() => _tab = value),
          destinations: const [NavigationDestination(icon: Icon(Icons.mic), label: 'Besprechung'),
            NavigationDestination(icon: Icon(Icons.folder), label: 'Verlauf'),
            NavigationDestination(icon: Icon(Icons.settings), label: 'Server')],
        ),
      );
}
