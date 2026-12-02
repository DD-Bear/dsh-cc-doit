# SPDX-License-Identifier: MIT
# Operate on the active profile's rules extension. Verge renders it on reapply.
require 'yaml'
require 'json'
require 'fileutils'
require 'tempfile'

def load_yaml(path)
  YAML.safe_load(File.read(path), [], [], true) || {}
end

# Insert into the rule list without re-emitting unrelated YAML scalars or comments.
def prepend_rules(raw, key, rules)
  root = Psych.parse(raw).root
  raise 'expected a mapping' unless root.is_a?(Psych::Nodes::Mapping)
  pair = root.children.each_slice(2).find { |k, _| k.respond_to?(:value) && k.value == key }
  node = pair ? pair.last : root
  lines = raw.lines
  line = lines.fetch(node.start_line)
  column = node.start_column
  values = rules.map { |r| JSON.generate(r) }
  newline = raw.include?("\r\n") ? "\r\n" : "\n"
  if pair && node.is_a?(Psych::Nodes::Sequence) && line[column] == '['
    line.insert(column + 1, values.join(', ') + (node.children.empty? ? '' : ', '))
  elsif pair && node.is_a?(Psych::Nodes::Sequence) && line[column] == '-'
    lines.insert(node.start_line, values.map { |v| (' ' * column) + '- ' + v + newline }.join)
  elsif !pair && line[column] == '{'
    line.insert(column + 1, JSON.generate(key) + ': [' + values.join(', ') + ']' + (root.children.empty? ? '' : ', '))
  elsif !pair && line[0, column].strip.empty?
    lines.insert(node.start_line, (' ' * column) + key + ': [' + values.join(', ') + ']' + newline)
  else
    raise 'unsupported YAML rules layout; configuration left intact'
  end
  lines.join
end

def replace(path, content, preserve: false)
  Tempfile.create('cc-doit', File.dirname(path)) do |f|
    if preserve
      original = File.stat(path)
      # macOS cp -p carries ACLs, ownership and mode onto the new inode.
      raise 'cannot retain configuration metadata' unless system('/bin/cp', '-p', path, f.path)
      copied = f.stat
      raise 'configuration owner or group changed' unless [copied.uid, copied.gid] == [original.uid, original.gid]
      f.truncate(0)
    end
    f.write(content)
    f.close
    File.rename(f.path, path)
  end
end

begin
  action, root, state, group, standalone = ARGV
  standalone = nil if standalone.to_s.empty?
  journal = File.join(state, 'verge-route.json')
  FileUtils.mkdir_p(state)
  File.open(journal + '.lock', 'a', 0600) do |lock|
    lock.flock(File::LOCK_EX)
    saved = JSON.parse(File.read(journal)) if File.exist?(journal)
    if action == 'rollback' && !saved
      puts JSON.generate(status: 'no-saved-change')
      exit
    end
    if action == 'rollback'
      path = saved.fetch('path')
    elsif standalone
      path = File.realpath(standalone)
    else
      index = load_yaml(File.join(root, 'profiles.yaml'))
      items = index.fetch('items')
      profile = items.find { |p| p['uid'] == index['current'] }
      uid = profile.fetch('option').fetch('rules')
      item = items.find { |p| p['uid'] == uid && p['type'] == 'rules' }
      name = item.fetch('file')
      raise 'invalid extension path' unless File.basename(name) == name
      path = File.join(root, 'profiles', name)
    end
    raw = File.read(path)
    config = load_yaml(path)
    key = standalone ? 'rules' : 'prepend'
    prepend = config.fetch(key, [])
    if action == 'status'
      runtime_config = standalone ? config : load_yaml(File.join(root, 'clash-verge.yaml'))
      puts JSON.generate(controller_socket: runtime_config['external-controller-unix'], managed: !!saved, active_profile: saved && saved['path'] == path,
                         rules: saved && saved['rules'], configured: !!(saved && saved['path'] == path && prepend.take(4) == saved['rules']))
    elsif action == 'apply'
      raise 'invalid proxy group' if group.to_s.strip.empty? || group.match?(/[,\r\n]/)
      groups = (standalone ? config : load_yaml(File.join(root, 'clash-verge.yaml'))).fetch('proxy-groups')
      raise 'unknown proxy group' unless groups.any? { |g| g['name'] == group }
      rules = %w[anthropic.com claude.ai claude.com claudeusercontent.com].map { |d| "DOMAIN-SUFFIX,#{d},#{group}" }
      after = prepend_rules(raw, key, rules)
      raise 'rule insertion changed YAML structure' unless YAML.safe_load(after, [], [], true) == config.merge(key => rules + prepend)
      if saved
        raise 'rollback existing changes first' unless saved['path'] == path && saved['rules'] == rules && [saved['before'], saved['after']].include?(raw)
        after = saved['after']
      else
        replace(journal, JSON.generate(path: path, rules: rules, before: raw, after: after))
      end
      replace(path, after, preserve: true) unless raw == after
      puts JSON.generate(status: 'configured-reapply-profile')
    else
      raise 'rules file changed since apply; backup retained' unless [saved['before'], saved['after']].include?(raw)
      replace(path, saved['before'], preserve: true) unless raw == saved['before']
      File.unlink(journal)
      puts JSON.generate(status: 'restored-reapply-profile')
    end
  end
rescue StandardError => e
  warn "Clash Verge rules: #{e.class}: #{e.message.lines.first}" unless e.is_a?(Psych::SyntaxError)
  exit 2
end
