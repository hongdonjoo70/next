import {
  BarChart,
  BookOpen,
  Bot,
  Brain,
  Calendar,
  Code,
  FileText,
  GitBranch,
  Image,
  Languages,
  Layers,
  Mic,
  Sparkles,
} from 'lucide-react';

export const ICON_MAP = {
  Layers,
  BookOpen,
  Bot,
  Calendar,
  FileText,
  Code,
  Sparkles,
  Languages,
  Image,
  BarChart,
  Mic,
  GitBranch,
  Brain,
};

const COLOR_MAP = {
  blue: 'bg-blue-100 text-blue-600',
  indigo: 'bg-indigo-100 text-indigo-600',
  violet: 'bg-violet-100 text-violet-600',
  cyan: 'bg-cyan-100 text-cyan-600',
  emerald: 'bg-emerald-100 text-emerald-600',
  amber: 'bg-amber-100 text-amber-600',
  rose: 'bg-rose-100 text-rose-600',
  teal: 'bg-teal-100 text-teal-600',
};

export function ServiceBadgeIcon({ iconKey, badgeColor, size = 'md' }) {
  const IconComp = ICON_MAP[iconKey] || Sparkles;
  const colorCls = COLOR_MAP[badgeColor] || 'bg-slate-100 text-slate-700';
  const sizeCls = size === 'sm' ? 'w-10 h-10 rounded-xl' : 'w-12 h-12 rounded-2xl';
  const iconCls = size === 'sm' ? 'w-5 h-5' : 'w-6 h-6';

  return (
    <span className={`${sizeCls} ${colorCls} inline-flex items-center justify-center shrink-0`}>
      <IconComp className={iconCls} aria-hidden="true" />
    </span>
  );
}

export const SERVICE_IMAGE_MAP = {
  'app-01': '/service-icons/app-01.svg',
  'app-02': '/artworks/02_starry_night.jpg',
  'app-03': '/service-icons/app-03.svg',
  'app-04': '/service-icons/app-04.svg',
  'app-05': '/service-icons/app-05.svg',
  'app-06': '/service-icons/app-06.svg',
  'app-07': '/service-icons/app-07.png',
  'app-08': '/service-icons/app-08.png',
  'app-09': '/service-icons/app-09.svg',
  'app-10': '/service-icons/app-10.svg',
  'app-11': '/service-icons/app-11.svg',
  'app-12': '/service-icons/app-12.svg',
  'app-13': '/service-icons/app-13.svg',
  'app-14': '/service-icons/app-14.svg',
  'app-15': '/service-icons/app-15.svg',
};

export function getServiceImageUrl(slug) {
  return SERVICE_IMAGE_MAP[slug] || '/service-icons/app-06.svg';
}

export default function ServiceIconCard({ service, onClick, testId, category }) {
  const imageUrl = getServiceImageUrl(service.slug);

  return (
    <button
      type="button"
      onClick={() => onClick(service)}
      data-testid={testId || `service-icon-${service.slug}`}
      data-service-slug={service.slug}
      data-category={category || undefined}
      aria-label={service.name}
      className="group flex flex-col items-center justify-center text-center gap-2 w-[116px] sm:w-[128px] px-2 py-2.5 rounded-2xl bg-white border border-slate-200 shadow-sm hover:border-indigo-300 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 transition-all"
    >
      <div className="w-[80px] h-[80px] sm:w-24 sm:h-24 rounded-xl overflow-hidden bg-slate-900 ring-1 ring-slate-200/80 shadow-xs shrink-0">
        <img
          src={imageUrl}
          alt={service.name}
          data-testid={`service-card-image-${service.slug}`}
          className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-105"
        />
      </div>
      <div
        data-testid={`service-card-title-${service.slug}`}
        className="font-semibold text-slate-900 text-xs sm:text-sm leading-snug line-clamp-2"
      >
        {service.name}
      </div>
    </button>
  );
}
