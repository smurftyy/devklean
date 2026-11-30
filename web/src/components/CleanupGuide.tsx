import React from 'react';
import { REPO_URL } from '../data';
import { Check, Terminal, Trash2 } from 'lucide-react';

export default function CleanupGuide() {
  return (
    <div id="cleanup" className="mt-10 scroll-mt-24 border-t border-[#333333] pt-8">
      <div className="mb-6 max-w-2xl">
        <p className="font-mono text-[11px] uppercase tracking-[0.12em] text-[#ADADAD]">The actual commands</p>
        <h3 className="mt-2 text-[24px] font-medium tracking-[-0.02em]">Dry run first, then the real thing.</h3>
        <p className="mt-2 text-[14px] leading-relaxed text-[#ADADAD]">The same three commands on macOS, Linux and Windows. Replace <code className="font-mono text-[#F5F5F5]">./my-project</code> with your project folder.</p>
      </div>
      <ol className="grid gap-6 lg:grid-cols-3 lg:gap-8">
        <li className="min-w-0 border-t border-[#666666] pt-4">
          <h4 className="flex items-center gap-2 text-[15px] font-medium"><Terminal className="h-4 w-4" aria-hidden="true" />1. Preview what would move</h4>
          <code className="mt-3 block select-all break-words rounded-[6px] bg-[#191919] p-3 font-mono text-[13px] leading-relaxed">devklean clean ./my-project --dry-run</code>
          <p className="mt-3 text-[14px] leading-relaxed text-[#ADADAD]">Lists every folder that would move, with sizes. Nothing changes.</p>
        </li>
        <li className="min-w-0 border-t border-[#666666] pt-4">
          <h4 className="flex items-center gap-2 text-[15px] font-medium"><Check className="h-4 w-4" aria-hidden="true" />2. Confirm the listed batch</h4>
          <code className="mt-3 block select-all break-words rounded-[6px] bg-[#191919] p-3 font-mono text-[13px] leading-relaxed">devklean clean ./my-project</code>
          <p className="mt-3 text-[14px] leading-relaxed text-[#ADADAD]">Scans again and asks before moving <strong className="font-medium text-[#F5F5F5]">every listed folder</strong>, respecting your exclusions. Decline and nothing moves.</p>
        </li>
        <li className="min-w-0 border-t border-[#666666] pt-4">
          <h4 className="flex items-center gap-2 text-[15px] font-medium"><Trash2 className="h-4 w-4" aria-hidden="true" />3. Review what moved</h4>
          <code className="mt-3 block select-all break-words rounded-[6px] bg-[#191919] p-3 font-mono text-[13px] leading-relaxed">devklean history</code>
          <p className="mt-3 text-[14px] leading-relaxed text-[#ADADAD]">Shows when each cleanup ran, how much it moved, and how. Items stay in your system trash until you empty it.</p>
        </li>
      </ol>
      <p className="mt-6 border-t border-[#333333] pt-4 text-[13px] leading-relaxed text-[#ADADAD]">Want to choose individual folders? Use <code className="font-mono text-[#F5F5F5]">devklean clean ./my-project -i</code> on macOS or Linux. On Windows, use a narrower project path or <a href={`${REPO_URL}#configuration`} target="_blank" rel="noopener noreferrer" className="text-[#F5F5F5] underline underline-offset-4">configured exclusions</a> to control the batch.</p>
    </div>
  );
}
