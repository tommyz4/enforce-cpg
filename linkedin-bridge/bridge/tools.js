// MCP tool catalog + translation to the extension's RPC methods.
//
// The tool schemas here are what the MCP client (Claude) sees. `toolToRpc`
// validates/normalizes arguments and returns { method, params } to hand to the
// extension — or { dryRun } to short-circuit with a preview (used by writes
// that were not explicitly confirmed).

export const TOOLS = [
  {
    name: 'linkedin_status',
    description:
      'Health check for the LinkedIn bridge. Reports whether the browser ' +
      'extension is connected, whether message-sending is currently armed, and ' +
      'how much of the hourly/daily request budget remains. Call this first if ' +
      'anything seems stuck.',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'get_me',
    description: 'Get the signed-in member\'s own basic profile (name, headline, URN).',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'get_profile',
    description:
      'Fetch a member\'s profile by their public identifier — the slug in their ' +
      'profile URL, e.g. for linkedin.com/in/jane-doe-123 the publicId is ' +
      '"jane-doe-123". Returns positions, education, headline and more.',
    inputSchema: {
      type: 'object',
      properties: {
        publicId: { type: 'string', description: 'The /in/<publicId> slug.' },
      },
      required: ['publicId'],
      additionalProperties: false,
    },
  },
  {
    name: 'search_people',
    description: 'Search people by keywords (name, title, company). Returns a page of results.',
    inputSchema: {
      type: 'object',
      properties: {
        keywords: { type: 'string' },
        count: { type: 'integer', minimum: 1, maximum: 25, default: 10 },
      },
      required: ['keywords'],
      additionalProperties: false,
    },
  },
  {
    name: 'search_jobs',
    description:
      'Search job postings. Supports keywords, a location string, and an ' +
      'optional remote-only filter. Returns a page of postings with title, ' +
      'company, location and jobId.',
    inputSchema: {
      type: 'object',
      properties: {
        keywords: { type: 'string' },
        location: { type: 'string', description: 'Free-text location, e.g. "Berlin" or "Remote".' },
        remote: { type: 'boolean', description: 'Restrict to remote roles.', default: false },
        count: { type: 'integer', minimum: 1, maximum: 25, default: 10 },
      },
      required: ['keywords'],
      additionalProperties: false,
    },
  },
  {
    name: 'get_job',
    description: 'Get full details for one job posting by its numeric jobId (from search_jobs).',
    inputSchema: {
      type: 'object',
      properties: { jobId: { type: 'string' } },
      required: ['jobId'],
      additionalProperties: false,
    },
  },
  {
    name: 'list_conversations',
    description: 'List the most recent message threads in the inbox (participants + last message).',
    inputSchema: {
      type: 'object',
      properties: { count: { type: 'integer', minimum: 1, maximum: 20, default: 10 } },
      additionalProperties: false,
    },
  },
  {
    name: 'get_conversation',
    description: 'Read messages in one thread by conversationId (from list_conversations).',
    inputSchema: {
      type: 'object',
      properties: {
        conversationId: { type: 'string' },
        count: { type: 'integer', minimum: 1, maximum: 50, default: 20 },
      },
      required: ['conversationId'],
      additionalProperties: false,
    },
  },
  {
    name: 'send_message',
    description:
      'Send a message into an existing conversation. THIS IS A WRITE ACTION. It ' +
      'only goes through when (a) you pass confirm:true AND (b) the user has ' +
      'armed sending in the extension popup. Without confirm:true this returns a ' +
      'preview and sends nothing. Keep messages personal and human — this is not ' +
      'for bulk outreach.',
    inputSchema: {
      type: 'object',
      properties: {
        conversationId: { type: 'string', description: 'Target thread id from list_conversations.' },
        text: { type: 'string', description: 'The message body.' },
        confirm: { type: 'boolean', description: 'Must be true to actually send.', default: false },
      },
      required: ['conversationId', 'text'],
      additionalProperties: false,
    },
  },
];

export function toolToRpc(name, args) {
  switch (name) {
    case 'get_me':
      return { method: 'get_me', params: {} };

    case 'get_profile':
      requireStr(args, 'publicId');
      return { method: 'get_profile', params: { publicId: args.publicId.trim() } };

    case 'search_people':
      requireStr(args, 'keywords');
      return { method: 'search_people', params: { keywords: args.keywords, count: clampCount(args.count, 10, 25) } };

    case 'search_jobs':
      requireStr(args, 'keywords');
      return {
        method: 'search_jobs',
        params: {
          keywords: args.keywords,
          location: typeof args.location === 'string' ? args.location : '',
          remote: !!args.remote,
          count: clampCount(args.count, 10, 25),
        },
      };

    case 'get_job':
      requireStr(args, 'jobId');
      return { method: 'get_job', params: { jobId: String(args.jobId).trim() } };

    case 'list_conversations':
      return { method: 'list_conversations', params: { count: clampCount(args.count, 10, 20) } };

    case 'get_conversation':
      requireStr(args, 'conversationId');
      return { method: 'get_conversation', params: { conversationId: args.conversationId, count: clampCount(args.count, 20, 50) } };

    case 'send_message': {
      requireStr(args, 'conversationId');
      requireStr(args, 'text');
      if (args.confirm !== true) {
        return {
          dryRun: {
            preview: true,
            willSend: false,
            reason: 'confirm was not true — nothing was sent.',
            conversationId: args.conversationId,
            text: args.text,
            note: 'Re-call with confirm:true, and make sure sending is armed in the extension popup.',
          },
        };
      }
      return { method: 'send_message', params: { conversationId: args.conversationId, text: args.text } };
    }

    default:
      throw new Error(`unknown tool: ${name}`);
  }
}

function requireStr(args, key) {
  if (typeof args[key] !== 'string' || args[key].trim() === '') {
    throw new Error(`missing required string argument: ${key}`);
  }
}
function clampCount(v, dflt, max) {
  const n = Number.isFinite(v) ? Math.floor(v) : dflt;
  return Math.max(1, Math.min(max, n));
}
