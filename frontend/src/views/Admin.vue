<template>
  <div class="page">
    <header class="brand">
      <div class="kicker">ADMIN · VOCABULARY</div>
      <h1>词库管理</h1>
      <div class="muted">共 {{ total }} 个单词 · 增删改后立即生效</div>
    </header>

    <div class="toolbar">
      <input
        v-model="search"
        class="search"
        type="search"
        placeholder="搜索单词或中文释义…"
        autocomplete="off"
      />
      <el-select
        v-model="pageSources"
        class="filter-select"
        multiple
        collapse-tags
        collapse-tags-tooltip
        clearable
        placeholder="全部文件"
        @change="onPageSourcesChange"
      >
        <el-option
          v-for="opt in pageSourceOptions"
          :key="opt.source"
          :label="`${opt.source || '手动添加'}（${opt.count}）`"
          :value="opt.source"
        />
      </el-select>
      <button class="btn ghost" @click="openImport">导入 PDF</button>
      <button class="btn ghost" @click="openFillDialog">补例句</button>
      <button class="btn ghost" @click="openRootsFillDialog">补词根</button>
      <button class="btn ghost" @click="openAudioDialog">补充读音</button>
      <GenerationStatus
        v-if="audioBatchTask"
        class="toolbar-gen"
        :status="audioBatchTask.status"
        :error-code="audioBatchTask.error_code"
        :error-message="audioBatchTask.error_message"
        :queue-position="audioBatchTask.queue_position"
        :progress="audioBatchTask.progress"
        :result="audioBatchTask.result"
        type-label="读音"
        :retry-busy="audioRunning"
        @retry="runAudioFill"
      />
      <button class="btn primary" @click="openCreate">+ 新增单词</button>
    </div>

    <div class="ex-filter">
      <button
        class="chip"
        :class="{ active: exampleFilter === 'all' }"
        @click="setExampleFilter('all')"
      >全部 <b>{{ exampleStats.total }}</b></button>
      <button
        class="chip"
        :class="{ active: exampleFilter === 'with' }"
        @click="setExampleFilter('with')"
      >有例句 <b>{{ exampleStats.with_example }}</b></button>
      <button
        class="chip"
        :class="{ active: exampleFilter === 'none' }"
        @click="setExampleFilter('none')"
      >无例句 <b>{{ exampleStats.missing }}</b></button>
    </div>

    <div class="ex-filter">
      <button
        class="chip"
        :class="{ active: rootsFilter === 'all' }"
        @click="setRootsFilter('all')"
      >全部 <b>{{ rootsStats.total }}</b></button>
      <button
        class="chip"
        :class="{ active: rootsFilter === 'with' }"
        @click="setRootsFilter('with')"
      >有词根 <b>{{ rootsStats.with_roots }}</b></button>
      <button
        class="chip"
        :class="{ active: rootsFilter === 'none' }"
        @click="setRootsFilter('none')"
      >无词根 <b>{{ rootsStats.missing }}</b></button>
    </div>

    <div class="bulk">
      <el-checkbox
        :model-value="allChecked"
        :indeterminate="someChecked && !allChecked"
        :disabled="!words.length"
        @change="toggleAll"
      >全选本页</el-checkbox>
      <span v-if="selected.size" class="bulk-count">已选 {{ selected.size }} 个</span>
      <div class="bulk-actions">
        <button v-if="selected.size" class="mini" @click="clearSelection">取消选择</button>
        <button
          v-if="selected.size"
          class="mini danger"
          :disabled="deleting"
          @click="removeSelected"
        >{{ deleting ? '删除中…' : `删除所选（${selected.size}）` }}</button>
      </div>
    </div>

    <div class="rows">
      <article
        v-for="(row, i) in words"
        :key="row.id"
        class="row"
        :class="{ selected: selected.has(row.id) }"
      >
        <el-checkbox
          class="tick"
          :model-value="selected.has(row.id)"
          @change="toggleOne(row.id)"
          @click.stop
        />
        <div class="num">{{ (page - 1) * pageSize + i + 1 }}</div>
        <div class="main">
          <div class="line">
            <span class="word">{{ row.word }}</span>
            <span class="ipa">{{ row.ipa }}</span>
            <span class="pos">{{ parsePos(row.pos).join(' ') }}</span>
          </div>
          <div class="cn">{{ row.cn }}</div>
          <div class="flags">
            <div class="roots-status" :class="{ on: hasRoots(row) }">
              <span class="roots-dot"></span>
              {{ hasRoots(row) ? '有拆解' : '暂无拆解' }}
            </div>
            <div class="roots-status" :class="{ on: row.has_audio }">
              <span class="roots-dot"></span>
              {{ row.has_audio ? '有读音' : '缺读音' }}
            </div>
          </div>
          <div class="eg-view">
            <template v-if="(row.example_en || '').trim()">
              <div class="eg-en" :title="row.example_en">{{ row.example_en }}</div>
              <div class="eg-foot">
                <span v-if="(row.example_zh || '').trim()" class="eg-zh" :title="row.example_zh">{{ row.example_zh }}</span>
                <span v-else class="eg-tag">缺中文</span>
              </div>
            </template>
            <span v-else class="eg-none">暂无例句</span>
          </div>
        </div>
        <div class="actions">
          <button class="mini" @click="openEdit(row)">编辑</button>
          <button class="mini danger" @click="remove(row)">删除</button>
        </div>
      </article>
      <div v-if="!words.length" class="empty">{{ loading ? '加载中…' : '没有匹配的单词' }}</div>
    </div>

    <div class="pager">
      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[20, 50, 100, 200]"
        :pager-count="5"
        layout="total, prev, pager, next, sizes"
        @current-change="load"
        @size-change="reload"
      />
    </div>

    <p class="hint">词表编号与序号由系统自动维护 · 新增单词首次发音时会自动生成音频</p>

    <el-dialog
      v-model="importDialog"
      title="导入 PDF 单词表"
      width="920px"
      class="import-dialog"
      append-to-body
      :close-on-click-modal="false"
      @closed="resetImport"
    >
      <!-- 第一步：选择文件 -->
      <div v-if="!preview" class="import-pick">
        <el-upload
          ref="uploadRef"
          drag
          :auto-upload="false"
          :limit="1"
          accept="application/pdf,.pdf"
          :on-change="onFileChange"
          :on-remove="onFileRemove"
          :on-exceed="onExceed"
        >
          <div class="drop-title">把单词表 PDF 拖到这里，或点击选择</div>
          <div class="drop-sub">支持 Daily背单词 的 List PDF · 解析后先预览校验，确认后才写入词库</div>
        </el-upload>
        <div class="pick-note">
          解析规则：序号列 + 英文单词列 + 中文释义列；缺中文释义的条目会标红且不能导入，缺词性、库内重复的条目会提示。
        </div>

        <div class="pick-fields">
          <label class="pick-field">
            <span class="pick-label">目标目录</span>
            <el-select v-model="importDirId" placeholder="选择目录" class="pick-control">
              <el-option :value="0" label="未分类" />
              <el-option v-for="d in importDirs" :key="d.id" :value="d.id" :label="d.name" />
            </el-select>
          </label>
          <button type="button" class="lnk" @click="newDirOpen = !newDirOpen">＋ 新建目录</button>
        </div>

        <div v-if="newDirOpen" class="pick-fields">
          <label class="pick-field">
            <span class="pick-label">新目录名</span>
            <input v-model="newDirName" class="inp" spellcheck="false" maxlength="40" />
          </label>
          <button type="button" class="btn" :disabled="dirCreating" @click="createImportDir">
            {{ dirCreating ? '创建中…' : '创建' }}
          </button>
        </div>

        <div class="pick-fields">
          <label class="pick-field">
            <span class="pick-label">保存文件名</span>
            <input
              v-model="importName"
              class="inp"
              spellcheck="false"
              @input="scheduleNameCheck"
            />
          </label>
        </div>
        <div v-if="nameCheck && nameCheck.available === false" class="pick-warn">
          ⚠ 文件名「{{ nameCheck.normalized_name || importName }}」已存在
          <button type="button" class="lnk" @click="useSuggestedName">
            改用 {{ nameCheck.suggested_name }}
          </button>
          <label class="pick-overwrite">
            <input v-model="overwriteExisting" type="checkbox" />
            覆盖同名文件
          </label>
        </div>
        <div v-else-if="checkingName" class="pick-checking">正在检查文件名…</div>
      </div>

      <!-- 第二步：预览校验 -->
      <div v-else class="import-preview">
        <div class="imp-summary">
          <div class="imp-file">
            <b>{{ preview.file_name }}</b>
            <span>目标词表 List {{ preview.list_no }}</span>
            <span>目录：{{ preview.dir_name || '未分类' }}</span>
          </div>
          <div class="imp-stats">
            <span class="stat">共 <b>{{ preview.summary.total }}</b></span>
            <span class="stat ok">可导入 <b>{{ preview.summary.importable ?? (preview.summary.ok + preview.summary.warn + preview.summary.duplicate) }}</b></span>
            <span v-if="preview.summary.merged_groups" class="stat merge">合并 <b>{{ preview.summary.merged_groups }}</b> 组</span>
            <span class="stat warn">提示 <b>{{ preview.summary.warn }}</b></span>
            <span class="stat dup">重复 <b>{{ preview.summary.duplicate }}</b></span>
            <span class="stat err">错误 <b>{{ preview.summary.error }}</b></span>
          </div>
        </div>

        <div v-if="preview.problems.length" class="imp-problems">
          <span v-for="(p, i) in preview.problems" :key="i">· {{ p }}</span>
        </div>

        <div class="imp-table">
          <div class="imp-row imp-head">
            <span>序号</span>
            <span>单词</span>
            <span>词性</span>
            <span>中文释义</span>
            <span>状态</span>
          </div>
          <template v-for="(e, i) in preview.entries" :key="i">
            <div class="imp-row" :class="e.status">
              <span class="imp-seq">{{ e.seq }}</span>
              <span class="imp-cell">
                <input
                  v-if="e.status !== 'error'"
                  v-model="e.word"
                  class="inp sm"
                  spellcheck="false"
                />
                <span v-else class="imp-static">{{ e.word || '—' }}</span>
              </span>
              <span class="imp-pos">
                <input
                  v-if="e.status !== 'error'"
                  v-model="e.posText"
                  class="inp sm"
                  spellcheck="false"
                  placeholder="n., adj."
                />
                <span v-else class="imp-static">{{ (e.pos || []).join('/') || '—' }}</span>
              </span>
              <span class="imp-cell">
                <input
                  v-if="e.status !== 'error'"
                  v-model="e.cn"
                  class="inp sm"
                />
                <span v-else class="imp-static">{{ e.cn || '—' }}</span>
              </span>
              <span class="imp-status">
                <em v-if="sourceCount(e) > 1" class="tag merge">{{ sourceCount(e) }} 来源</em>
                <em v-if="e.status === 'ok'" class="tag ok">正常</em>
                <em v-else-if="e.status === 'warn'" class="tag warn">提示</em>
                <em v-else-if="e.status === 'duplicate'" class="tag dup">重复</em>
                <em v-else class="tag err">错误</em>
                <span v-if="e.status === 'duplicate'" class="seg">
                  <button
                    type="button"
                    :class="{ on: e.action === 'merge' }"
                    @click="setAction(e, 'merge')"
                  >合并</button>
                  <button
                    type="button"
                    :class="{ on: e.action === 'replace' }"
                    @click="setAction(e, 'replace')"
                  >覆盖</button>
                  <button
                    type="button"
                    :class="{ on: e.action === 'skip' }"
                    @click="setAction(e, 'skip')"
                  >跳过</button>
                </span>
                <button
                  v-if="canCompare(e)"
                  type="button"
                  class="lnk"
                  @click="e.expanded = !e.expanded"
                >{{ e.expanded ? '收起' : '对照' }}</button>
                <span v-if="e.issues.length" class="imp-msg">{{ issueText(e) }}</span>
              </span>
            </div>
            <div v-if="canCompare(e) && e.expanded" class="imp-compare" :class="{ two: !e.existing }">
              <div class="cmp-col">
                <div class="cmp-head">
                  <span>① 词库已有</span>
                  <span class="cmp-sub" v-if="e.existing">List {{ e.existing.list_no }} #{{ e.existing.seq }}</span>
                  <span class="cmp-sub" v-else>未收录</span>
                </div>
                <div v-if="e.existing" class="cmp-body">
                  <div v-for="(s, si) in (e.existing.senses || [])" :key="si" class="cmp-line">
                    <em v-if="s.pos" class="pos">{{ s.pos }}</em>{{ (s.cn || []).join(' / ') }}
                  </div>
                  <div v-if="e.existing.ipa" class="cmp-meta">音标 {{ e.existing.ipa }}</div>
                  <div class="cmp-meta">来源 {{ e.existing.source || '—' }}</div>
                  <div class="cmp-meta">库内释义仅对照，合并不会删除；整条替换请用「覆盖」</div>
                </div>
                <div v-else class="cmp-body cmp-meta">
                  {{ e.status === 'duplicate'
                    ? `库内已存在（List ${e.existing_list_no || '?'}），当前服务未返回原释义`
                    : '词库中没有该词' }}
                </div>
              </div>
              <div class="cmp-col">
                <div class="cmp-head">
                  <span>② 本次 PDF</span>
                  <span class="cmp-sub">{{ pdfSources(e).length }} 条来源</span>
                </div>
                <div
                  v-for="c in pdfSources(e)"
                  :key="c.id"
                  class="cmp-src"
                  :class="{ off: !sourceUsed(e, c.id) }"
                >
                  <label class="cmp-src-head">
                    <input
                      type="checkbox"
                      :checked="sourceUsed(e, c.id)"
                      @change="toggleSource(e, c.id)"
                    />
                    {{ c.source }} #{{ c.seq }}
                  </label>
                  <div v-for="(s, si) in (c.senses || [])" :key="si" class="cmp-line">
                    <em v-if="s.pos" class="pos">{{ s.pos }}</em>{{ (s.cn || []).join(' / ') }}
                  </div>
                  <div v-if="e.dict_filled && e.dict_filled.includes('ipa') && !c.ipa" class="cmp-meta">音标词典补</div>
                </div>
              </div>
              <div class="cmp-col">
                <div class="cmp-head">
                  <span>③ 合并结果</span>
                  <span class="cmp-sub">可编辑</span>
                </div>
                <div v-for="(b, bi) in previewSenses(e)" :key="bi" class="cmp-bucket">
                  <em class="pos">{{ b.pos || '其他' }}</em>
                  <span
                    v-for="(a, ai) in b.atoms"
                    :key="ai"
                    class="chip"
                    :class="{ off: atomRemoved(e, a) }"
                    :title="atomTitle(e, a)"
                  >
                    {{ a.cn }}
                    <button v-if="!atomRemoved(e, a)" type="button" class="chip-x" @click="removeAtom(e, a)">×</button>
                    <button v-else type="button" class="chip-x" @click="restoreAtom(e, a)">+</button>
                  </span>
                </div>
                <input
                  v-model="e.cn"
                  class="inp sm cmp-cn"
                  :disabled="e.action === 'replace'"
                  @input="e.cnTouched = true"
                />
                <div class="cmp-meta">
                  <button type="button" class="lnk" @click="autoMerge(e)">恢复自动合并</button>
                  <span v-if="e.cnTouched">已手工调整，不再跟随来源勾选</span>
                </div>
                <div v-for="(n, ni) in (e.merge_notes || [])" :key="ni" class="cmp-meta">· {{ n }}</div>
              </div>
            </div>
          </template>
        </div>
      </div>

      <template #footer>
        <div class="dialog-actions">
          <template v-if="!preview">
            <button class="btn" @click="importDialog = false">取消</button>
            <button class="btn primary" :disabled="parsing || !selectedFile" @click="parsePdfFile">
              {{ parsing ? '解析中…' : '解析预览' }}
            </button>
          </template>
          <template v-else>
            <span class="footer-note">
              将导入 {{ importCount }} 条 · 跳过 {{ skipCount }} 条<template v-if="mergedCount"> · 合并 {{ mergedCount }} 条重复</template>
            </span>
            <button class="btn" @click="resetImport">重新选择</button>
            <button class="btn primary" :disabled="importing || !importCount" @click="confirmImport">
              {{ importing ? '导入中…' : '确认导入' }}
            </button>
          </template>
        </div>
      </template>
    </el-dialog>

    <el-dialog
      v-model="dialog"
      :title="editingId ? '编辑单词' : '新增单词'"
      width="560px"
      class="word-dialog"
      append-to-body
      :close-on-click-modal="false"
    >
      <div class="form">
        <div class="grid2">
          <label class="field word-field">
            <span>单词 *</span>
            <div class="word-row">
              <input v-model="form.word" class="inp" placeholder="例如 intestine" />
              <button
                class="btn autofill"
                :disabled="lookingUp || !form.word.trim()"
                @click="autoFill"
              >{{ lookingUp ? '填充中…' : '自动填充' }}</button>
              <el-select v-model="lookupProvider" class="provider-select">
                <el-option label="在线词典" value="api" />
                <el-option label="本地模型" value="local" />
              </el-select>
            </div>
          </label>
          <label class="field">
            <span>音标</span>
            <input v-model="form.ipa" class="inp" placeholder="/ɪnˈtestɪn/" />
          </label>
          <label class="field">
            <span>词性（逗号分隔）</span>
            <input v-model="form.posText" class="inp" placeholder="n., adj." />
          </label>
          <label class="field cn-field">
            <span>中文释义 *</span>
            <input v-model="form.cn" class="inp" placeholder="肠；内部的" />
          </label>
        </div>

        <div v-if="lookupTasks.length" class="lookup-tasks">
          <div v-for="item in lookupTasks" :key="item.field" class="lookup-task">
            <span class="lookup-label">{{ item.field === 'roots' ? '词根' : '例句' }}</span>
            <GenerationStatus
              :status="item.status"
              :error-code="item.error_code"
              :error-message="item.error_message"
              :queue-position="item.queue_position"
              :result="item.result"
              :type-label="item.field === 'roots' ? '词根' : '例句'"
              @retry="autoFill"
            />
          </div>
        </div>

        <div class="field">
          <span class="field-head">
            <span>词根词缀</span>
            <button
              type="button"
              class="btn ghost mini-action"
              :disabled="generatingRoots || !form.word.trim()"
              @click.prevent="generateRoots"
            >{{ generatingRoots ? '生成中…' : '生成拆解' }}</button>
          </span>
          <input
            v-model="form.roots"
            class="inp"
            placeholder="intestin-（肠）+ -al"
            @input="onRootsInput"
          />
          <GenerationStatus
            v-if="rootsTask"
            class="roots-gen"
            :status="rootsTask.status"
            :error-code="rootsTask.error_code"
            :error-message="rootsTask.error_message"
            :queue-position="rootsTask.queue_position"
            :type-label="'词根'"
            :retry-busy="generatingRoots"
            @retry="generateRoots"
          />
        </div>

        <label class="field">
          <span>同族词</span>
          <input v-model="form.kin" class="inp" placeholder="intestinal, intestine" />
        </label>

        <div v-if="showRootsPreview" class="roots-preview">
          <WordRootsCard v-bind="rootsPreview" />
        </div>

        <label class="field">
          <span>英文例句</span>
          <textarea v-model="form.example_en" class="inp" rows="2" placeholder="The small intestine absorbs most nutrients."></textarea>
        </label>

        <label class="field">
          <span>例句中文</span>
          <textarea v-model="form.example_zh" class="inp" rows="2" placeholder="小肠吸收食物中大部分营养。"></textarea>
        </label>

        <label class="field">
          <span>例句高亮词（留空默认用单词）</span>
          <input v-model="form.example_hw" class="inp" placeholder="intestine" />
        </label>
      </div>

      <template #footer>
        <div class="dialog-actions">
          <button
            v-if="editingId"
            class="btn ghost push-left"
            title="清空例句字段，保存后生效"
            @click="clearExampleFields"
          >清空例句</button>
          <button class="btn" @click="dialog = false">取消</button>
          <button class="btn primary" :disabled="saving" @click="save">
            {{ saving ? '保存中…' : '保存' }}
          </button>
        </div>
      </template>
    </el-dialog>

    <el-dialog
      v-model="fillDialog"
      title="补例句"
      width="540px"
      class="fill-dialog"
      append-to-body
      :close-on-click-modal="false"
      :show-close="true"
    >
      <div class="fill-body">
        <div class="fill-field">
          <div class="fill-label">范围</div>
          <div class="fill-scopes">
            <button
              v-for="s in fillScopeOptions"
              :key="s.key"
              class="fill-scope"
              :class="{ active: fillScope === s.key }"
              :disabled="s.disabled || filling"
              @click="fillScope = s.key"
            >
              <span class="fill-scope-name">{{ s.name }}</span>
              <span class="fill-scope-count">{{ s.count }} 词</span>
            </button>
          </div>
        </div>

        <div v-if="fillScope !== 'selected'" class="fill-field">
          <div class="fill-label">筛选条件</div>
          <el-select
            v-model="fillSources"
            class="filter-select wide"
            multiple
            collapse-tags
            collapse-tags-tooltip
            clearable
            placeholder="全部导入文件"
            :disabled="filling"
            @change="refreshFillCounts"
          >
            <el-option
              v-for="opt in pageSourceOptions"
              :key="opt.source"
              :label="`${opt.source || '手动添加'}（${opt.count}）`"
              :value="opt.source"
            />
          </el-select>
          <input
            v-model="fillSearch"
            class="inp"
            placeholder="关键词（单词或中文释义），留空为全部"
            :disabled="filling"
            @input="onFillSearchInput"
          />
        </div>

        <div class="fill-field">
          <div class="fill-label">补例句方式</div>
          <div class="fill-methods">
            <button
              type="button"
              class="fill-method"
              :class="{ active: fillProvider === 'api' }"
              :disabled="filling"
              @click="fillProvider = 'api'"
            >
              <b>在线词典 API</b>
              <span>有道双语例句为主，词典接口与翻译兜底；免费公开接口，个别单词可能查不到</span>
            </button>
            <button
              type="button"
              class="fill-method"
              :class="{ active: fillProvider === 'local', off: !localStatus.available }"
              :disabled="filling || !localStatus.available"
              @click="fillProvider = 'local'"
            >
              <b>本地模型 · LM Studio</b>
              <span v-if="localStatus.available">
                已连接{{ localStatus.model ? '：' + localStatus.model : '' }}；离线生成，速度取决于本机配置
              </span>
              <span v-else>未检测到本地服务（{{ localStatus.base_url }}），启动 LM Studio Server 后重新打开本弹窗</span>
            </button>
          </div>
        </div>

        <div v-if="fillTask" class="fill-gen">
          <GenerationStatus
            :status="fillTask.status"
            :error-code="fillTask.error_code"
            :error-message="fillTask.error_message"
            :queue-position="fillTask.queue_position"
            :progress="fillTask.progress"
            :result="fillTask.result"
            type-label="例句"
            :retry-busy="filling"
            @retry="runFill"
          />
        </div>
        <div v-if="filling" class="fill-progress">
          <div class="fill-bar"><i :style="{ width: fillPercent + '%' }"></i></div>
          <span>{{ fillStatus }}</span>
        </div>
        <div v-else-if="fillResult" class="fill-result">
          成功 <b>{{ fillResult.filled }}</b> 条，失败 {{ fillResult.failed }} 条
        </div>
      </div>

      <template #footer>
        <div class="dialog-actions">
          <span class="fill-note">{{ fillSummary }}</span>
          <button class="btn" @click="fillDialog = false">关闭</button>
          <button v-if="filling" class="btn danger" @click="cancelFill">取消任务</button>
          <button v-else class="btn primary" :disabled="!fillCount" @click="runFill">
            {{ fillTask && !fillTaskFinished ? '重新提交' : '开始补例句' }}
          </button>
        </div>
      </template>
    </el-dialog>

    <el-dialog
      v-model="rootsDialog"
      title="批量补全词根"
      width="540px"
      class="fill-dialog"
      append-to-body
      :close-on-click-modal="false"
      :show-close="true"
    >
      <div class="fill-body">
        <div class="fill-field">
          <div class="fill-label">范围</div>
          <div class="fill-scopes">
            <button
              type="button"
              class="fill-scope"
              :class="{ active: rootsScope === 'missing' }"
              :disabled="rootsRunning"
              @click="rootsScope = 'missing'"
            >
              <span class="fill-scope-name">缺少拆解</span>
              <span class="fill-scope-count">{{ rootsStats.missing }} 词</span>
            </button>
            <button
              type="button"
              class="fill-scope"
              :class="{ active: rootsScope === 'all' }"
              :disabled="rootsRunning"
              @click="rootsScope = 'all'"
            >
              <span class="fill-scope-name">全部单词</span>
              <span class="fill-scope-count">{{ rootsStats.total }} 词</span>
            </button>
          </div>
        </div>

        <div class="fill-field">
          <div class="fill-label">数据来源</div>
          <div class="fill-methods single">
            <div class="fill-method active">
              <b>内置词典 + 本地模型</b>
              <span v-if="localStatus.available">
                已连接{{ localStatus.model ? '：' + localStatus.model : '' }}；未命中内置词典时调用本地模型
              </span>
              <span v-else>
                本地模型不可用，仅使用内置词典（{{ localStatus.base_url }}）
              </span>
            </div>
          </div>
        </div>

        <div class="fill-hint">
          单次最多 500 个单词；关闭弹窗不会中断后台任务。
        </div>

        <div v-if="rootsBatchTask" class="fill-gen">
          <GenerationStatus
            :status="rootsBatchTask.status"
            :error-code="rootsBatchTask.error_code"
            :error-message="rootsBatchTask.error_message"
            :queue-position="rootsBatchTask.queue_position"
            :progress="rootsBatchTask.progress"
            :result="rootsBatchTask.result"
            type-label="词根"
            :retry-busy="rootsRunning"
            @retry="runRootsFill"
          />
        </div>
        <div v-if="rootsRunning" class="fill-progress">
          <div class="fill-bar"><i :style="{ width: rootsPercent + '%' }"></i></div>
          <span>{{ rootsStatusText }}</span>
        </div>
        <div v-else-if="rootsResult" class="fill-result">
          成功 <b>{{ rootsResult.filled }}</b> 个，失败 {{ rootsResult.failed }} 个
        </div>
      </div>

      <template #footer>
        <div class="dialog-actions">
          <span class="fill-note">
            {{ rootsScope === 'missing'
              ? `当前筛选下有 ${rootsStats.missing} 个单词缺少结构化拆解`
              : `当前筛选下共 ${rootsStats.total} 个单词，已有拆解会被覆盖` }}
          </span>
          <button class="btn" @click="rootsDialog = false">关闭</button>
          <button v-if="rootsRunning" class="btn danger" @click="cancelRootsFill">取消任务</button>
          <button v-else class="btn primary" :disabled="!rootsTarget" @click="runRootsFill">
            {{ rootsBatchTask && !rootsTaskFinished ? '重新提交' : '开始补全' }}
          </button>
        </div>
      </template>
    </el-dialog>

    <el-dialog
      v-model="audioDialog"
      title="补充读音"
      width="540px"
      class="fill-dialog"
      append-to-body
      :close-on-click-modal="false"
      :show-close="true"
    >
      <div class="fill-body">
        <div class="fill-field">
          <div class="fill-label">范围</div>
          <div class="fill-scopes">
            <button
              type="button"
              class="fill-scope"
              :class="{ active: audioScope === 'missing' }"
              :disabled="audioRunning || audioCounting"
              @click="audioScope = 'missing'"
            >
              <span class="fill-scope-name">当前筛选</span>
              <span class="fill-scope-count">{{ audioStats.missing }} 词</span>
            </button>
            <button
              type="button"
              class="fill-scope"
              :class="{ active: audioScope === 'all' }"
              :disabled="audioRunning || audioCounting"
              @click="audioScope = 'all'"
            >
              <span class="fill-scope-name">全部词库</span>
              <span class="fill-scope-count">{{ audioAllStats.missing }} 词</span>
            </button>
          </div>
        </div>

        <div class="fill-field">
          <div class="fill-label">读音来源</div>
          <div class="fill-methods single">
            <div class="fill-method active">
              <b>统一美式发音 · edge-tts</b>
              <span>与现有单词发音同一音色，生成后缓存为本地 mp3，不引入第二套音源</span>
            </div>
          </div>
        </div>

        <div class="fill-hint">
          单次最多 500 个单词；同一时间只运行一个读音任务；关闭弹窗不会中断后台任务。
        </div>

        <div v-if="audioBatchTask" class="fill-gen">
          <GenerationStatus
            :status="audioBatchTask.status"
            :error-code="audioBatchTask.error_code"
            :error-message="audioBatchTask.error_message"
            :queue-position="audioBatchTask.queue_position"
            :progress="audioBatchTask.progress"
            :result="audioBatchTask.result"
            type-label="读音"
            :retry-busy="audioRunning"
            @retry="runAudioFill"
          />
        </div>
        <div v-if="audioRunning" class="fill-progress">
          <div class="fill-bar"><i :style="{ width: audioPercent + '%' }"></i></div>
          <span>{{ audioStatusText }}</span>
        </div>
        <div v-else-if="audioResult" class="fill-result">
          成功 <b>{{ audioResult.filled }}</b> 个，失败 {{ audioResult.failed }} 个
        </div>
      </div>

      <template #footer>
        <div class="dialog-actions">
          <span class="fill-note">
            {{ audioCounting
              ? '统计中…'
              : audioScope === 'all'
                ? `全库有 ${audioAllStats.missing} 个单词缺少读音`
                : `当前筛选下有 ${audioStats.missing} 个单词缺少读音` }}
          </span>
          <button class="btn" @click="audioDialog = false">关闭</button>
          <button v-if="audioRunning" class="btn danger" @click="cancelAudioFill">取消任务</button>
          <button v-else class="btn primary" :disabled="!audioTarget || audioCounting" @click="runAudioFill">
            {{ audioBatchTask && !audioTaskFinished ? '重新提交' : '开始补充读音' }}
          </button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, onMounted, onUnmounted } from 'vue'
import {
  searchWords,
  createWord,
  updateWord,
  deleteWord,
  deleteWords,
  getMissingExampleCount,
  getExampleStats,
  getAudioStats,
  getLocalModelStatus,
  getSources,
  getRootsStats,
  createGenerationTasks,
  createGenerationBatch,
  cancelGenerationBatch,
  getGenerationTasks,
  previewPdf,
  commitPdf,
  getFileDirs,
  createFileDir,
  checkFileName,
  lookupWord
} from '../api'
import { ElMessage, ElMessageBox } from 'element-plus'
import WordRootsCard from '../components/WordRootsCard.vue'
import GenerationStatus from '../components/GenerationStatus.vue'
import { watchGenerationTask } from '../composables/generationTasks'

const words = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const search = ref('')
const loading = ref(false)
const dialog = ref(false)
const saving = ref(false)
const editingId = ref(null)

/* ---------------- example display & quick filter ---------------- */

const exampleFilter = ref('all')
const exampleStats = ref({ total: 0, with_example: 0, missing: 0 })

const setExampleFilter = (key) => {
  if (exampleFilter.value === key) return
  exampleFilter.value = key
  reload()
}

const rootsFilter = ref('all')

const setRootsFilter = (key) => {
  if (rootsFilter.value === key) return
  rootsFilter.value = key
  reload()
}

const loadStats = async () => {
  try {
    const { data } = await getExampleStats({
      search: search.value || undefined,
      sources: sourceQuery(pageSources.value)
    })
    exampleStats.value = data
  } catch {
    exampleStats.value = { total: total.value, with_example: 0, missing: 0 }
  }
}

/* ---------------- source filter (admin only, not shared) ---------------- */

const pageSourceOptions = ref([])
const pageSources = ref([])

const sourceQuery = (list) => (list.length ? list.join('\u0001') : undefined)

const loadPageSources = async () => {
  try {
    const { data } = await getSources()
    pageSourceOptions.value = (data || []).filter(item => item.source && item.count)
  } catch {
    pageSourceOptions.value = []
  }
}

const onPageSourcesChange = () => {
  reload()
}

const emptyRootsData = () => ({
  parts: [],
  explanation: '',
  kin: [],
  source: '',
  decomposable: null
})

const newForm = () => ({
  word: '',
  ipa: '',
  posText: '',
  cn: '',
  roots: '',
  roots_data: emptyRootsData(),
  kin: '',
  example_en: '',
  example_zh: '',
  example_hw: ''
})

const form = reactive(newForm())

const lookupProvider = ref('api')
const lookingUp = ref(false)
const lookupTasks = ref([])

const applyLookupResult = (field, result) => {
  if (!result) return
  if (field === 'examples') {
    if (result.en) form.example_en = result.en
    if (result.zh) form.example_zh = result.zh
  } else if (field === 'roots' && (result.parts?.length || result.decomposable === false)) {
    const preservedKin = form.kin
    applyRootsData(result)
    if (!result.kin?.length) form.kin = preservedKin
  }
}

const autoFill = async () => {
  const word = form.word.trim()
  if (!word) {
    ElMessage.warning('请先输入单词')
    return
  }
  if (lookingUp.value) return
  lookingUp.value = true
  try {
    const { data } = await lookupWord({ word, provider: lookupProvider.value })
    let filled = 0
    const apply = (key, val) => {
      if (val !== undefined && val !== null && String(val).trim() !== '') {
        form[key] = val
        filled++
      }
    }
    apply('ipa', data.ipa)
    apply('posText', (data.pos || []).join(', '))
    apply('cn', data.cn)
    apply('roots', data.roots)
    apply('kin', data.kin)
    apply('example_en', data.example_en)
    apply('example_zh', data.example_zh)
    apply('example_hw', data.example_hw)
    if ((data.roots || '').trim() || (data.kin || '').trim()) {
      form.roots_data = emptyRootsData()
    }
    if (data.tasks?.length) {
      lookupTasks.value = data.tasks
        .filter(item => item.status !== 'succeeded' && item.task_id)
        .map(item => ({ ...item }))
      for (const item of data.tasks) {
        if (item.status === 'succeeded') {
          applyLookupResult(item.field, item.result)
          continue
        }
        if (!item.task_id) continue
        watchGenerationTask(item.task_id, {
          onUpdate: (task) => {
            const index = lookupTasks.value.findIndex(entry => entry.field === item.field)
            if (index >= 0) lookupTasks.value[index] = { ...lookupTasks.value[index], ...task }
            else lookupTasks.value.push({ ...item, ...task })
          },
          onFinish: (task) => {
            const index = lookupTasks.value.findIndex(entry => entry.field === item.field)
            if (task.status === 'succeeded') {
              applyLookupResult(item.field, task.result)
              if (index >= 0) lookupTasks.value.splice(index, 1)
              ElMessage.success(`${item.field === 'roots' ? '词根' : '例句'}已生成并填充`)
            } else if (index >= 0) {
              lookupTasks.value[index] = { ...lookupTasks.value[index], ...task }
            }
          }
        })
        filled += 1
      }
    }
    if (filled) {
      ElMessage.success(`已填充 ${filled} 个字段`)
    } else {
      ElMessage.warning('未获取到可填充的内容，请手动填写')
    }
  } catch {
    ElMessage.error('自动填充失败，请手动填写')
  } finally {
    lookingUp.value = false
  }
}

const parsePos = (pos) => {
  if (Array.isArray(pos)) return pos
  try {
    return JSON.parse(pos || '[]')
  } catch {
    return []
  }
}

const load = async () => {
  loading.value = true
  clearSelection()
  loadStats()
  loadRootsStats()
  try {
    const { data } = await searchWords({
      page: page.value,
      page_size: pageSize.value,
      search: search.value || undefined,
      sources: sourceQuery(pageSources.value),
      examples:
        exampleFilter.value === 'all'
          ? undefined
          : exampleFilter.value === 'with'
            ? 'has'
            : 'none',
      roots:
        rootsFilter.value === 'all'
          ? undefined
          : rootsFilter.value === 'with'
            ? 'has'
            : 'none'
    })
    words.value = data.items
    total.value = data.total
  } catch {
    ElMessage.error('加载失败')
  } finally {
    loading.value = false
  }
}

const reload = () => {
  page.value = 1
  load()
}

let searchTimer = null
watch(search, () => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(reload, 280)
})

const openCreate = () => {
  editingId.value = null
  Object.assign(form, newForm())
  dialog.value = true
}

const openEdit = (row) => {
  editingId.value = row.id
  Object.assign(form, {
    word: row.word,
    ipa: row.ipa,
    posText: parsePos(row.pos).join(', '),
    cn: row.cn,
    roots: row.roots,
    roots_data: row.roots_data || emptyRootsData(),
    kin: row.kin,
    example_en: row.example_en,
    example_zh: row.example_zh,
    example_hw: row.example_hw
  })
  dialog.value = true
}

const clearExampleFields = () => {
  form.example_en = ''
  form.example_zh = ''
  form.example_hw = ''
}

/* ---------------- structured roots ---------------- */

const rootsPreview = computed(() => ({
  parts: form.roots_data?.parts || [],
  explanation: form.roots_data?.explanation || '',
  kin: form.roots_data?.kin || [],
  rawRoots: form.roots || '',
  decomposable: form.roots_data?.decomposable === false
}))

const showRootsPreview = computed(() => {
  const preview = rootsPreview.value
  return preview.parts.length > 0 || preview.decomposable || !!preview.rawRoots.trim()
})

const rootsTextFromParts = (parts) => (parts || []).map((part) => {
  const text = (part.text || '').trim().replace(/^-+|-+$/g, '')
  if (!text) return ''
  const formText = part.type === 'prefix'
    ? `${text}-`
    : part.type === 'suffix'
      ? `-${text}`
      : text
  return part.meaning ? `${formText}（${part.meaning}）` : formText
}).filter(Boolean).join(' + ')

const applyRootsData = (data) => {
  form.roots_data = data
  form.roots = data?.decomposable === false
    ? '不可拆解'
    : rootsTextFromParts(data.parts || [])
  form.kin = (data.kin || []).join(', ')
}

const rootsResultUsable = (result) =>
  !!result && (!!(result.parts || []).length || result.decomposable === false)

const applyRootsResult = (result) => {
  applyRootsData(result)
  if (result.decomposable === false) {
    ElMessage.info('该词为单纯词，暂无可拆解词根')
  } else {
    ElMessage.success('已生成词根拆解')
  }
}

const rootsTask = ref(null)
const generatingRoots = ref(false)

const generateRoots = async () => {
  const word = form.word.trim()
  if (!word) {
    ElMessage.warning('请先输入单词')
    return
  }
  if (generatingRoots.value) return
  generatingRoots.value = true
  rootsTask.value = { status: 'pending', queue_position: 1 }
  try {
    const { data } = await createGenerationTasks({
      type: 'roots',
      targets: [{ word }],
      provider: 'auto',
      force: true
    })
    const item = data.tasks?.[0]
    if (!item) {
      generatingRoots.value = false
      rootsTask.value = null
      return
    }
    rootsTask.value = item
    if (!item.id) {
      generatingRoots.value = false
      if (rootsResultUsable(item.result)) {
        applyRootsResult(item.result)
      } else {
        ElMessage.warning('未生成有效拆解，可手动填写或换一个词')
      }
      return
    }
    watchGenerationTask(item.id, {
      onUpdate: (task) => { rootsTask.value = task },
      onFinish: (task) => {
        generatingRoots.value = false
        rootsTask.value = task
        if (task.status === 'succeeded' && rootsResultUsable(task.result)) {
          applyRootsResult(task.result)
        } else if (task.error_code === 'model_unconfigured') {
          ElMessage.warning('未配置本地模型，请到设置页配置后重试')
        } else if (task.status !== 'cancelled') {
          ElMessage.error(task.error_message || '生成失败，可重试')
        }
      },
      onTimeout: () => {
        generatingRoots.value = false
        ElMessage.info('后台仍在生成，稍后重新生成即可')
      }
    })
  } catch (e) {
    generatingRoots.value = false
    rootsTask.value = null
    ElMessage.error(e?.response?.data?.detail || '生成失败，请检查本地模型或网络')
  }
}

const onRootsInput = () => {
  if ((form.roots_data?.parts || []).length) {
    form.roots_data = emptyRootsData()
  }
}

const hasRoots = (row) => (row.roots_data?.parts || []).length > 0

const save = async () => {
  if (!form.word.trim()) {
    ElMessage.warning('请填写单词')
    return
  }
  const payload = {
    word: form.word.trim(),
    ipa: form.ipa.trim(),
    pos: form.posText.split(/[,，、]/).map(s => s.trim()).filter(Boolean),
    cn: form.cn.trim(),
    roots: form.roots.trim(),
    roots_data: form.roots_data || emptyRootsData(),
    kin: form.kin.trim(),
    example_en: form.example_en.trim(),
    example_zh: form.example_zh.trim(),
    example_hw: form.example_hw.trim()
  }
  saving.value = true
  try {
    if (editingId.value) {
      await updateWord(editingId.value, payload)
      ElMessage.success('已保存')
    } else {
      await createWord(payload)
      ElMessage.success('已新增')
    }
    dialog.value = false
    load()
  } catch (err) {
    ElMessage.error(err?.response?.data?.detail || '保存失败')
  } finally {
    saving.value = false
  }
}

const remove = async (row) => {
  try {
    await ElMessageBox.confirm(`确定删除「${row.word}」吗？`, '删除单词', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return
  }
  try {
    await deleteWord(row.id)
    ElMessage.success({ message: '已删除', duration: 3000 })
    if (words.value.length === 1 && page.value > 1) page.value--
    loadPageSources()
    load()
  } catch {
    ElMessage.error('删除失败')
  }
}

/* ---------------- batch selection ---------------- */

const selected = ref(new Set())
const deleting = ref(false)

const allChecked = computed(() =>
  words.value.length > 0 && words.value.every(w => selected.value.has(w.id))
)
const someChecked = computed(() => words.value.some(w => selected.value.has(w.id)))

const clearSelection = () => {
  selected.value = new Set()
}

const toggleOne = (id) => {
  const next = new Set(selected.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selected.value = next
}

const toggleAll = (checked) => {
  selected.value = checked ? new Set(words.value.map(w => w.id)) : new Set()
}

const removeSelected = async () => {
  const ids = [...selected.value]
  if (!ids.length) return
  try {
    await ElMessageBox.confirm(
      `确定删除所选的 ${ids.length} 个单词吗？此操作不可恢复。`,
      '批量删除',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return
  }
  deleting.value = true
  try {
    const { data } = await deleteWords(ids)
    ElMessage.success({ message: `已删除 ${data.deleted} 个单词`, duration: 3000 })
    if (ids.length >= words.value.length && page.value > 1) page.value--
    loadPageSources()
    load()
  } catch {
    ElMessage.error('删除失败')
  } finally {
    deleting.value = false
  }
}

/* ---------------- fill examples dialog ---------------- */

const fillDialog = ref(false)
const fillScope = ref('missing')
const fillProvider = ref('api')
const localStatus = ref({ available: false, model: '', base_url: 'http://127.0.0.1:1234/v1' })
const fillSources = ref([])
const fillSearch = ref('')
const missingCount = ref(0)
const allCount = ref(0)
const counting = ref(false)
const filling = ref(false)
const fillPercent = ref(0)
const fillStatus = ref('')
const fillResult = ref(null)

const fillCount = computed(() => {
  if (fillScope.value === 'selected') return selected.value.size
  return fillScope.value === 'missing' ? missingCount.value : allCount.value
})

const fillScopeOptions = computed(() => [
  { key: 'selected', name: '选中的单词', count: selected.value.size, disabled: !selected.value.size },
  { key: 'missing', name: '未有例句', count: missingCount.value, disabled: false },
  { key: 'all', name: '全部单词', count: allCount.value, disabled: false }
])

const fillSummary = computed(() => {
  if (counting.value) return '统计中…'
  const n = fillCount.value
  if (!n) return '没有需要处理的单词'
  if (fillScope.value === 'selected') return `将处理选中的 ${n} 个单词，已有例句会被覆盖`
  if (fillScope.value === 'missing') return `当前筛选下有 ${n} 个单词缺例句`
  return `当前筛选下共 ${n} 个单词，已有例句会被覆盖`
})

const refreshFillCounts = async () => {
  counting.value = true
  try {
    const params = {
      search: fillSearch.value || undefined,
      sources: sourceQuery(fillSources.value)
    }
    const [missingRes, allRes] = await Promise.all([
      getMissingExampleCount(params),
      searchWords({ ...params, page: 1, page_size: 1 })
    ])
    missingCount.value = missingRes.data.count || 0
    allCount.value = allRes.data.total || 0
  } catch {
    missingCount.value = 0
    allCount.value = 0
  } finally {
    counting.value = false
  }
}

let fillSearchTimer = null
const onFillSearchInput = () => {
  clearTimeout(fillSearchTimer)
  fillSearchTimer = setTimeout(refreshFillCounts, 320)
}

const openFillDialog = async () => {
  fillResult.value = null
  fillStatus.value = ''
  fillPercent.value = 0
  if (fillTask.value && !fillTaskFinished.value) {
    filling.value = true
    fillStatus.value = '后台任务进行中…'
  } else {
    filling.value = false
  }
  fillSearch.value = search.value || ''
  fillSources.value = [...pageSources.value]
  fillScope.value =
    exampleFilter.value === 'none'
      ? 'missing'
      : selected.value.size
        ? 'selected'
        : 'missing'
  fillDialog.value = true
  refreshLocalStatus()
  await refreshFillCounts()
}

const refreshLocalStatus = async () => {
  try {
    const { data } = await getLocalModelStatus()
    localStatus.value = { ...localStatus.value, ...data }
  } catch {
    localStatus.value = { ...localStatus.value, available: false, model: '' }
  }
  if (!localStatus.value.available && fillProvider.value === 'local') {
    fillProvider.value = 'api'
  }
}

const fillTask = ref(null)
const settledFillTasks = new Set()
const generationWatchers = new Map()
const rememberWatcher = (id, stop) => {
  const previous = generationWatchers.get(id)
  if (previous) previous()
  generationWatchers.set(id, stop)
}
const fillTaskFinished = computed(
  () => !!fillTask.value && ['succeeded', 'failed', 'skipped', 'cancelled'].includes(fillTask.value.status)
)

const onFillUpdate = (task) => {
  fillTask.value = task
  const total = task.progress?.total || fillCount.value
  const done = task.progress?.done || 0
  fillPercent.value = total ? Math.min(100, Math.round((done / total) * 100)) : 0
  fillStatus.value = `已处理 ${done} / ${total}`
  if (!['succeeded', 'failed', 'skipped', 'cancelled'].includes(task.status)) return
  if (task.id && settledFillTasks.has(task.id)) return
  if (task.id) settledFillTasks.add(task.id)

  filling.value = false
  const result = task.result || {}
  fillResult.value = {
    filled: result.succeeded || 0,
    translated: result.succeeded || 0,
    failed: result.failed || 0
  }
  if (result.no_work) {
    ElMessage.info('没有需要处理的单词')
  } else if (result.succeeded) {
    ElMessage.success(`已补全 ${result.succeeded} 条例句`)
  } else if (task.status !== 'cancelled') {
    ElMessage.warning(task.error_message || '没有查到可用例句')
  }
  if (task.status === 'cancelled') ElMessage.info('批量任务已取消')
  refreshFillCounts()
  load()
}

const trackFillTask = (task) => {
  fillTask.value = task
  if (!task?.id || fillTaskFinished.value) {
    onFillUpdate(task || { status: 'skipped', result: { no_work: true } })
    return
  }
  fillStatus.value = '已提交，等待生成…'
  rememberWatcher(
    task.id,
    watchGenerationTask(task.id, {
      maxMs: 30 * 60 * 1000,
      onUpdate: onFillUpdate,
      onFinish: onFillUpdate,
      onTimeout: () => {
        filling.value = false
        ElMessage.info('任务仍在后台生成，可稍后重新打开查看进度')
      }
    })
  )
}

const runFill = async () => {
  if (!fillCount.value || filling.value) return
  const scope = fillScope.value === 'selected' ? 'ids' : fillScope.value === 'all' ? 'all' : 'missing'
  if (scope === 'ids' && !selected.value.length) {
    ElMessage.warning('请先选择单词')
    return
  }
  filling.value = true
  fillResult.value = null
  fillPercent.value = 0
  fillStatus.value = '提交中…'
  try {
    const { data } = await createGenerationBatch({
      type: 'examples',
      scope,
      ids: scope === 'ids' ? [...selected.value] : [],
      search: fillSearch.value || '',
      sources: fillSources.value,
      limit: Math.min(fillCount.value, 500),
      provider: fillProvider.value,
      force: scope === 'all'
    })
    trackFillTask(data.task)
  } catch (e) {
    filling.value = false
    const detail = e?.response?.data?.detail
    if (e?.response?.status === 409) ElMessage.warning(detail || '同时最多保留 2 个未完成的批量任务')
    else ElMessage.error(detail || '补例句失败，请稍后重试')
  }
}

const cancelFill = async () => {
  if (!fillTask.value?.id) return
  try {
    await cancelGenerationBatch(fillTask.value.id)
    fillStatus.value = '正在取消…'
  } catch {
    ElMessage.error('取消失败，请稍后重试')
  }
}

/* ---------------- batch roots ---------------- */

const rootsDialog = ref(false)
const rootsScope = ref('missing')
const rootsStats = ref({ total: 0, with_roots: 0, missing: 0 })
const rootsRunning = ref(false)
const rootsPercent = ref(0)
const rootsStatusText = ref('')
const rootsResult = ref(null)
const rootsBatchTask = ref(null)
const settledRootsTasks = new Set()
const rootsChainCount = ref(0)
const ROOTS_CHAIN_LIMIT = 10
const rootsTaskFinished = computed(
  () => !!rootsBatchTask.value && ['succeeded', 'failed', 'skipped', 'cancelled'].includes(rootsBatchTask.value.status)
)

const rootsTarget = computed(() =>
  rootsScope.value === 'missing' ? rootsStats.value.missing : rootsStats.value.total
)

const loadRootsStats = async () => {
  try {
    const { data } = await getRootsStats({
      search: search.value || undefined,
      sources: sourceQuery(pageSources.value)
    })
    rootsStats.value = data
  } catch {
    rootsStats.value = { total: 0, with_roots: 0, missing: 0 }
  }
}

const openRootsFillDialog = async () => {
  rootsResult.value = null
  rootsPercent.value = 0
  rootsStatusText.value = ''
  rootsScope.value = 'missing'
  if (rootsBatchTask.value && !rootsTaskFinished.value) {
    rootsRunning.value = true
    rootsStatusText.value = '后台任务进行中…'
  } else {
    rootsRunning.value = false
  }
  rootsDialog.value = true
  rootsChainCount.value = 0
  await Promise.all([refreshLocalStatus(), loadRootsStats()])
}

const onRootsUpdate = async (task) => {
  rootsBatchTask.value = task
  const total = task.progress?.total || rootsTarget.value
  const done = task.progress?.done || 0
  rootsPercent.value = total ? Math.min(100, Math.round((done / total) * 100)) : 0
  rootsStatusText.value = `已处理 ${done} / ${total}`
  if (!['succeeded', 'failed', 'skipped', 'cancelled'].includes(task.status)) return
  if (task.id && settledRootsTasks.has(task.id)) return
  if (task.id) settledRootsTasks.add(task.id)

  rootsRunning.value = false
  const result = task.result || {}
  rootsResult.value = {
    processed: done,
    filled: result.succeeded || 0,
    failed: result.failed || 0
  }
  if (result.no_work) {
    ElMessage.info('当前范围没有需要处理的单词')
  } else if (result.succeeded) {
    ElMessage.success(`已补全 ${result.succeeded} 个单词的词根拆解`)
  } else if (task.status !== 'cancelled') {
    ElMessage.warning(task.error_message || '没有生成有效拆解')
  }
  if (task.status === 'cancelled') ElMessage.info('批量任务已取消')
  await loadRootsStats()
  const canContinue =
    rootsScope.value === 'missing' &&
    task.status === 'succeeded' &&
    !result.no_work &&
    (result.succeeded || 0) > 0 &&
    rootsChainCount.value < ROOTS_CHAIN_LIMIT
  if (canContinue && rootsStats.value.missing > 0) {
    rootsChainCount.value += 1
    rootsStatusText.value = `继续处理剩余 ${rootsStats.value.missing} 个…`
    setTimeout(() => {
      if (!rootsRunning.value) runRootsFill()
    }, 500)
    return
  }
  load()
}

const trackRootsTask = (task) => {
  rootsBatchTask.value = task
  if (!task?.id || rootsTaskFinished.value) {
    onRootsUpdate(task || { status: 'skipped', result: { no_work: true } })
    return
  }
  rootsStatusText.value = '已提交，等待生成…'
  rememberWatcher(
    task.id,
    watchGenerationTask(task.id, {
      maxMs: 30 * 60 * 1000,
      onUpdate: onRootsUpdate,
      onFinish: onRootsUpdate,
      onTimeout: () => {
        rootsRunning.value = false
        ElMessage.info('任务仍在后台生成，可稍后重新打开查看进度')
      }
    })
  )
}

const runRootsFill = async () => {
  if (rootsRunning.value) return
  const target = rootsTarget.value
  if (!target) {
    ElMessage.info('当前范围没有需要处理的单词')
    return
  }
  rootsRunning.value = true
  rootsResult.value = null
  rootsPercent.value = 0
  rootsStatusText.value = '提交中…'
  const provider = localStatus.value.available ? 'auto' : 'builtin'
  try {
    const { data } = await createGenerationBatch({
      type: 'roots',
      scope: rootsScope.value,
      limit: Math.min(target, 100),
      provider,
      search: search.value || '',
      sources: pageSources.value,
      force: rootsScope.value === 'all'
    })
    trackRootsTask(data.task)
  } catch (e) {
    rootsRunning.value = false
    const detail = e?.response?.data?.detail
    if (e?.response?.status === 409) ElMessage.warning(detail || '同时最多保留 2 个未完成的批量任务')
    else ElMessage.error(detail || '批量补全词根失败，请稍后重试')
  }
}

const cancelRootsFill = async () => {
  if (!rootsBatchTask.value?.id) return
  try {
    await cancelGenerationBatch(rootsBatchTask.value.id)
    rootsStatusText.value = '正在取消…'
  } catch {
    ElMessage.error('取消失败，请稍后重试')
  }
}

/* ---------------- batch audio ---------------- */

const audioDialog = ref(false)
const audioScope = ref('missing')
const audioStats = ref({ total: 0, with_audio: 0, missing: 0 })
const audioAllStats = ref({ total: 0, with_audio: 0, missing: 0 })
const audioCounting = ref(false)
const audioRunning = ref(false)
const audioPercent = ref(0)
const audioStatusText = ref('')
const audioResult = ref(null)
const audioBatchTask = ref(null)
const settledAudioTasks = new Set()
const audioTaskFinished = computed(
  () =>
    !!audioBatchTask.value &&
    ['succeeded', 'failed', 'skipped', 'cancelled'].includes(audioBatchTask.value.status)
)
const audioTarget = computed(() =>
  audioScope.value === 'all' ? audioAllStats.value.missing : audioStats.value.missing
)

const loadAudioStats = async () => {
  audioCounting.value = true
  try {
    const [filtered, all] = await Promise.all([
      getAudioStats({
        search: search.value || undefined,
        sources: sourceQuery(pageSources.value)
      }),
      getAudioStats({})
    ])
    audioStats.value = filtered.data
    audioAllStats.value = all.data
  } catch {
    audioStats.value = { total: 0, with_audio: 0, missing: 0 }
    audioAllStats.value = { total: 0, with_audio: 0, missing: 0 }
  } finally {
    audioCounting.value = false
  }
}

const openAudioDialog = async () => {
  audioResult.value = null
  audioPercent.value = 0
  audioStatusText.value = ''
  audioScope.value = 'missing'
  if (audioBatchTask.value && !audioTaskFinished.value) {
    audioRunning.value = true
    audioStatusText.value = '后台任务进行中…'
  } else {
    audioRunning.value = false
  }
  audioDialog.value = true
  await loadAudioStats()
}

const onAudioUpdate = (task) => {
  audioBatchTask.value = task
  const total = task.progress?.total || audioTarget.value
  const done = task.progress?.done || 0
  audioPercent.value = total ? Math.min(100, Math.round((done / total) * 100)) : 0
  audioStatusText.value = `已处理 ${done} / ${total}`
  if (!['succeeded', 'failed', 'skipped', 'cancelled'].includes(task.status)) return
  if (task.id && settledAudioTasks.has(task.id)) return
  if (task.id) settledAudioTasks.add(task.id)

  audioRunning.value = false
  const result = task.result || {}
  if (!result.no_work) {
    audioResult.value = { filled: result.succeeded || 0, failed: result.failed || 0 }
  }
  if (result.no_work) {
    ElMessage.info('当前范围没有缺少读音的单词')
  } else if (result.succeeded) {
    ElMessage.success(`已补充 ${result.succeeded} 个单词的读音`)
  } else if (task.status !== 'cancelled') {
    ElMessage.warning(task.error_message || '读音生成失败，请稍后重试')
  }
  if (task.status === 'cancelled') ElMessage.info('读音任务已取消')
  loadAudioStats()
  load()
}

const trackAudioTask = (task) => {
  audioBatchTask.value = task
  if (!task?.id || audioTaskFinished.value) {
    onAudioUpdate(task || { status: 'skipped', result: { no_work: true } })
    return
  }
  audioStatusText.value = '已提交，等待生成…'
  rememberWatcher(
    task.id,
    watchGenerationTask(task.id, {
      maxMs: 30 * 60 * 1000,
      onUpdate: onAudioUpdate,
      onFinish: onAudioUpdate,
      onTimeout: () => {
        audioRunning.value = false
        ElMessage.info('任务仍在后台生成，可稍后重新打开查看进度')
      }
    })
  )
}

const runAudioFill = async () => {
  if (audioRunning.value) return
  const target = audioTarget.value
  if (!target) {
    ElMessage.info('当前范围没有缺少读音的单词')
    return
  }
  audioRunning.value = true
  audioResult.value = null
  audioPercent.value = 0
  audioStatusText.value = '提交中…'
  const scope = audioScope.value === 'all' ? 'all' : 'missing'
  try {
    const { data } = await createGenerationBatch({
      type: 'audio',
      scope,
      search: scope === 'all' ? '' : search.value || '',
      sources: scope === 'all' ? [] : [...pageSources.value],
      limit: Math.min(target, 500),
      provider: 'auto'
    })
    if (data.task?.reused) {
      ElMessage.info('已有读音任务在进行中，已切换到该任务')
    }
    trackAudioTask(data.task)
  } catch (e) {
    audioRunning.value = false
    const detail = e?.response?.data?.detail
    ElMessage.error(detail || '补充读音失败，请稍后重试')
  }
}

const cancelAudioFill = async () => {
  if (!audioBatchTask.value?.id) return
  try {
    await cancelGenerationBatch(audioBatchTask.value.id)
    audioStatusText.value = '正在取消…'
  } catch {
    ElMessage.error('取消失败，请稍后重试')
  }
}

/* ---------------- PDF import ---------------- */

const importDialog = ref(false)
const uploadRef = ref(null)
const selectedFile = ref(null)
const parsing = ref(false)
const importing = ref(false)
const preview = ref(null)
const overwriteExisting = ref(false)

const importDirs = ref([])
const importDirId = ref(0)
const importName = ref('')
const nameCheck = ref(null)
const checkingName = ref(false)
const newDirOpen = ref(false)
const newDirName = ref('')
const dirCreating = ref(false)
let nameTimer = null

const importDirName = computed(() => {
  if (!importDirId.value) return '未分类'
  const hit = importDirs.value.find(d => d.id === importDirId.value)
  return hit ? hit.name : '未分类'
})

const loadImportDirs = async () => {
  try {
    const { data } = await getFileDirs()
    importDirs.value = data
  } catch {
    importDirs.value = []
  }
}

const runNameCheck = async () => {
  const name = (importName.value || '').trim()
  if (!name) {
    nameCheck.value = null
    return
  }
  checkingName.value = true
  try {
    const { data } = await checkFileName(name)
    nameCheck.value = data
  } catch {
    nameCheck.value = null
  } finally {
    checkingName.value = false
  }
}

const scheduleNameCheck = () => {
  if (nameTimer) clearTimeout(nameTimer)
  nameTimer = setTimeout(runNameCheck, 300)
}

const useSuggestedName = () => {
  if (nameCheck.value?.suggested_name) {
    importName.value = nameCheck.value.suggested_name
    scheduleNameCheck()
  }
}

const createImportDir = async () => {
  const name = (newDirName.value || '').trim()
  if (!name) {
    ElMessage.warning('请输入目录名')
    return
  }
  dirCreating.value = true
  try {
    const { data } = await createFileDir(name)
    await loadImportDirs()
    importDirId.value = data.id
    newDirOpen.value = false
    newDirName.value = ''
    ElMessage.success(`已创建目录「${data.name}」`)
  } catch (err) {
    ElMessage.error(err?.response?.data?.detail || '新建目录失败')
  } finally {
    dirCreating.value = false
  }
}

const importRows = computed(() =>
  preview.value ? preview.value.entries.filter(e => e.status !== 'error') : []
)
const importCount = computed(() => importRows.value.filter(e => e.action !== 'skip').length)
const skipCount = computed(() =>
  preview.value ? preview.value.entries.length - importCount.value : 0
)
const mergedCount = computed(() => preview.value?.summary?.merged_entries || 0)

const issueText = (entry) => entry.issues.map(i => i.msg).join('；')

const sourceCount = (entry) => (entry.contributions || []).length
const pdfSources = (entry) => (entry.contributions || []).filter(c => c.origin === 'pdf')
const sourceUsed = (entry, id) => !(entry.excluded || []).includes(id)
const canCompare = (entry) =>
  entry.status === 'duplicate' ||
  (entry.merged_count || 1) > 1 ||
  (entry.contributions || []).length > 1
const atomKey = (cn) => (cn || '').replace(/\s+/g, '')

const normalizeSenses = (entry) => {
  const ids = (entry.contributions || []).map(c => c.id)
  return (entry.senses || []).map(b => ({
    pos: b.pos,
    atoms: (b.atoms && b.atoms.length)
      ? b.atoms
      : (b.cn || []).map(cn => ({ cn, from: ids }))
  }))
}

const previewSenses = (entry) => {
  const ids = new Set(
    (entry.contributions || []).filter(c => sourceUsed(entry, c.id)).map(c => c.id)
  )
  const out = []
  for (const bucket of normalizeSenses(entry)) {
    const atoms = bucket.atoms.filter(a =>
      !a.from || !a.from.length || a.from.some(id => ids.has(id))
    )
    if (atoms.length) out.push({ pos: bucket.pos, atoms })
  }
  return out
}

const atomRemoved = (entry, atom) =>
  (entry.removed || []).some(cn => atomKey(cn) === atomKey(atom.cn))

const mergedBuckets = (entry) =>
  previewSenses(entry)
    .map(b => ({ pos: b.pos, atoms: b.atoms.filter(a => !atomRemoved(entry, a)) }))
    .filter(b => b.atoms.length)

const renderSenses = (buckets) =>
  buckets.map(b => b.atoms.map(a => a.cn).join('，')).join('；')

const refreshCn = (entry) => {
  if (!entry.cnTouched) entry.cn = renderSenses(mergedBuckets(entry))
}

const toggleSource = (entry, id) => {
  if (!entry.excluded) entry.excluded = []
  const index = entry.excluded.indexOf(id)
  if (index >= 0) entry.excluded.splice(index, 1)
  else entry.excluded.push(id)
  refreshCn(entry)
}

const removeAtom = (entry, atom) => {
  if (!entry.removed) entry.removed = []
  entry.removed.push(atom.cn)
  refreshCn(entry)
}

const restoreAtom = (entry, atom) => {
  entry.removed = (entry.removed || []).filter(cn => atomKey(cn) !== atomKey(atom.cn))
  refreshCn(entry)
}

const autoMerge = (entry) => {
  entry.removed = []
  entry.excluded = []
  entry.cnTouched = false
  entry.cn = renderSenses(mergedBuckets(entry))
}

const atomTitle = (entry, atom) => {
  const names = (atom.from || []).map((id) => {
    const source = (entry.contributions || []).find(c => c.id === id)
    return source ? `${source.origin === 'db' ? '库内' : source.source} #${source.seq}` : id
  })
  return names.length ? `来自 ${names.join(' / ')}` : '合并结果'
}

const setAction = (entry, action) => {
  if (action === 'replace' && !window.confirm(`将用本次 PDF 释义完全替换库内「${entry.word}」的释义，确定？`)) {
    return
  }
  entry.action = action
}

const openImport = () => {
  resetImport()
  loadImportDirs()
  importDialog.value = true
}

const resetImport = () => {
  preview.value = null
  selectedFile.value = null
  parsing.value = false
  importing.value = false
  importName.value = ''
  nameCheck.value = null
  importDirId.value = 0
  overwriteExisting.value = false
  newDirOpen.value = false
  newDirName.value = ''
  uploadRef.value?.clearFiles?.()
}

const onFileChange = (file) => {
  if (!file.raw) return
  if (!/\.pdf$/i.test(file.name)) {
    ElMessage.warning('请选择 PDF 文件')
    uploadRef.value?.clearFiles?.()
    selectedFile.value = null
    return
  }
  selectedFile.value = file.raw
  importName.value = file.name
  overwriteExisting.value = false
  runNameCheck()
}

const onFileRemove = () => {
  selectedFile.value = null
  nameCheck.value = null
}

const onExceed = (files) => {
  uploadRef.value?.clearFiles?.()
  if (files[0]) uploadRef.value?.handleStart(files[0])
}

const parsePdfFile = async () => {
  if (!selectedFile.value) {
    ElMessage.warning('请先选择 PDF 文件')
    return
  }
  const name = (importName.value || '').trim()
  if (!name) {
    ElMessage.warning('请填写保存文件名')
    return
  }
  parsing.value = true
  try {
    const { data } = await previewPdf(selectedFile.value, undefined, importDirId.value, name)
    data.entries.forEach((entry) => {
      entry.posText = (entry.pos || []).join(', ')
      entry.existing = entry.existing || null
      entry.excluded = []
      entry.removed = []
      entry.cnTouched = false
      entry.action = entry.status === 'duplicate' ? 'merge' : 'insert'
      if (!entry.contributions || !entry.contributions.length) {
        entry.contributions = (entry.sources || []).map(s => ({
          id: `pdf:${s.seq}`,
          origin: 'pdf',
          used: true,
          source: s.file,
          list_no: data.list_no,
          seq: s.seq,
          ipa: entry.ipa || '',
          pos: entry.pos || [],
          cn: entry.cn || '',
          senses: entry.senses || []
        }))
      }
      entry.expanded = entry.status === 'duplicate'
    })
    preview.value = data
    importName.value = data.file_name || name
    nameCheck.value = {
      available: !data.name_conflict,
      normalized_name: data.file_name,
      suggested_name: data.suggested_name,
      existing: null
    }
    if (!data.entries.length) {
      ElMessage.warning('没有解析到单词，请确认 PDF 带有文本层')
    }
  } catch (err) {
    ElMessage.error(err?.response?.data?.detail || '解析失败')
  } finally {
    parsing.value = false
  }
}

const confirmImport = async () => {
  if (!preview.value || !importCount.value) return
  const entries = importRows.value.map(e => ({
    seq: e.seq,
    word: (e.word || '').trim(),
    ipa: e.ipa || '',
    pos: (e.posText || '').split(/[,，、/]+/).map(s => s.trim()).filter(Boolean),
    cn: (e.cn || '').trim(),
    senses: e.cnTouched
      ? []
      : mergedBuckets(e).map(b => ({ pos: b.pos, cn: b.atoms.map(a => a.cn) })),
    action: e.action === 'skip'
      ? 'skip'
      : (e.status === 'duplicate' ? e.action : 'insert'),
    existing_id: e.existing_id || null
  }))
  importing.value = true
  try {
    const { data } = await commitPdf({
      token: preview.value.token,
      file_name: (importName.value || '').trim() || preview.value.file_name,
      dir_id: preview.value.dir_id || 0,
      list_no: preview.value.list_no,
      overwrite_existing: overwriteExisting.value,
      entries
    })
    ElMessage.success(
      `导入完成：新增 ${data.inserted} 条，合并 ${data.merged || 0} 条，覆盖 ${data.updated} 条，跳过 ${data.skipped} 条`
    )
    importDialog.value = false
    resetImport()
    loadPageSources()
    reload()
  } catch (err) {
    ElMessage.error(err?.response?.data?.detail || '导入失败')
  } finally {
    importing.value = false
  }
}

const restoreActiveBatches = async () => {
  try {
    const [pending, running] = await Promise.all([
      getGenerationTasks({ status: 'pending', page_size: 200 }),
      getGenerationTasks({ status: 'running', page_size: 200 })
    ])
    const items = [...(pending.data.items || []), ...(running.data.items || [])]
      .filter((item) => !item.subject_id && item.progress)
      .sort((a, b) => b.id - a.id)
    const examplesTask = items.find((item) => item.type === 'examples')
    const rootsItem = items.find((item) => item.type === 'roots')
    const audioItem = items.find((item) => item.type === 'audio')
    if (examplesTask) {
      filling.value = true
      trackFillTask(examplesTask)
    }
    if (rootsItem) {
      rootsRunning.value = true
      trackRootsTask(rootsItem)
    }
    if (audioItem) {
      audioRunning.value = true
      trackAudioTask(audioItem)
    }
  } catch {
    // Restoring is best effort; the queue itself is unaffected.
  }
}

onMounted(() => {
  loadPageSources()
  load()
  restoreActiveBatches()
})

onUnmounted(() => {
  generationWatchers.forEach((stop) => stop())
  generationWatchers.clear()
})
</script>

<style scoped>
.page {
  max-width: 1100px;
  margin: 0 auto;
  padding: 34px 18px 80px;
}

.brand {
  text-align: center;
  margin-bottom: 20px;
}

.kicker {
  font-size: 11px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  color: var(--accent);
  font-weight: 700;
}

.brand h1 {
  font-size: 27px;
  letter-spacing: -0.02em;
  margin: 8px 0 6px;
  font-weight: 800;
  color: var(--ink);
}

.brand .muted {
  font-size: 12.5px;
  color: var(--muted);
}

.toolbar {
  display: flex;
  gap: 10px;
  margin-bottom: 14px;
}

.toolbar-gen {
  align-self: center;
}

.search {
  flex: 1;
  border: 1px solid var(--soft);
  background: var(--card);
  border-radius: 999px;
  padding: 11px 18px;
  font-size: 14px;
  font-family: inherit;
  color: var(--ink);
  outline: none;
  box-shadow: var(--shadow-soft);
}

.search:focus {
  border-color: var(--accent);
}

.search::placeholder {
  color: var(--muted);
}

.rows {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.bulk {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 10px;
  padding: 0 4px;
}

.ex-filter {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 10px;
  padding: 0 4px;
}

.chip {
  border: 1px solid var(--soft);
  background: var(--card);
  color: var(--zh);
  border-radius: 999px;
  padding: 6px 14px;
  font-size: 12px;
  font-weight: 600;
  font-family: inherit;
  cursor: pointer;
  transition: 0.14s;
}

.chip b {
  margin-left: 4px;
  font-variant-numeric: tabular-nums;
  opacity: 0.75;
}

.chip:hover {
  border-color: var(--edge);
}

.chip.active {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent);
}

.chip.active b {
  opacity: 1;
}

.eg-view {
  margin-top: 6px;
}

.eg-en {
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--zh);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.eg-zh {
  margin-top: 1px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--muted);
  display: -webkit-box;
  -webkit-line-clamp: 1;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.eg-tag {
  display: inline-block;
  margin-top: 3px;
  padding: 1px 7px;
  border-radius: 999px;
  background: rgba(201, 138, 40, 0.14);
  color: #b07d22;
  font-size: 10.5px;
  font-weight: 700;
}

.eg-none {
  font-size: 11.5px;
  color: var(--muted);
  opacity: 0.75;
}

.bulk :deep(.el-checkbox__label) {
  font-size: 12.5px;
  color: var(--muted);
}

.bulk-count {
  font-size: 12px;
  font-weight: 700;
  color: var(--accent);
}

.bulk-actions {
  margin-left: auto;
  display: flex;
  gap: 8px;
}

.row {
  display: grid;
  grid-template-columns: 24px 34px 1fr auto;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 12px;
  transition: 0.14s;
}

.row:hover {
  border-color: var(--edge);
}

.row.selected {
  border-color: var(--accent);
  background: var(--accent-soft);
}

.row .tick {
  height: auto;
}

.num {
  font-size: 12px;
  color: var(--muted);
  text-align: center;
  font-variant-numeric: tabular-nums;
}

.line {
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
}

.word {
  font-size: 16px;
  font-weight: 700;
  color: var(--ink);
}

.ipa {
  font-family: Cambria, 'Times New Roman', serif;
  font-size: 12.5px;
  color: var(--accent-2);
}

.pos {
  font-size: 11.5px;
  color: var(--muted);
}

.cn {
  font-size: 13px;
  color: var(--zh);
  margin-top: 2px;
}

.flags {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-top: 4px;
}

.flags .roots-status {
  margin-top: 0;
}

.roots-status {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin-top: 4px;
  font-size: 10.5px;
  color: var(--muted);
}

.roots-status.on {
  color: #3fa46a;
}

.roots-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--soft);
}

.roots-status.on .roots-dot {
  background: #3fa46a;
}

.actions {
  display: flex;
  gap: 8px;
}

.empty {
  text-align: center;
  color: var(--muted);
  font-size: 13.5px;
  padding: 40px 0;
}

.pager {
  display: flex;
  justify-content: center;
  margin-top: 18px;
}

.pager :deep(.el-pagination) {
  --el-color-primary: var(--accent);
  --el-text-color-primary: var(--zh);
  --el-text-color-regular: var(--muted);
  font-size: 12.5px;
}

.hint {
  text-align: center;
  font-size: 11.5px;
  color: var(--muted);
  margin-top: 26px;
  line-height: 1.9;
}

.form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.grid2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 12px;
  color: var(--muted);
}

.field-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.mini-action {
  padding: 3px 10px;
  font-size: 11px;
  font-weight: 600;
}

.roots-preview {
  grid-column: 1 / -1;
}

.roots-preview .roots-card {
  margin-top: 0;
}

.word-field {
  grid-column: 1 / -1;
}

.word-row {
  display: flex;
  gap: 8px;
  align-items: center;
}

.word-row .inp {
  flex: 1;
  min-width: 0;
}

.btn.autofill {
  padding: 9px 16px;
  font-size: 12.5px;
  white-space: nowrap;
  flex-shrink: 0;
}

.provider-select {
  width: 112px;
  flex-shrink: 0;
}

.provider-select :deep(.el-select__wrapper) {
  min-height: 36px;
}

.cn-field {
  grid-column: 1 / -1;
}

.dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

.dialog-actions .push-left {
  margin-right: auto;
}

@media (max-width: 640px) {
  .page {
    padding: 22px 12px 56px;
  }

  .brand h1 {
    font-size: 25px;
  }

  .grid2 {
    grid-template-columns: 1fr;
  }

  .word-row {
    flex-wrap: wrap;
  }

  .word-row .inp {
    flex: 1 1 100%;
  }

  .btn.autofill {
    flex: 1;
  }

  .provider-select {
    flex: 1;
    width: auto;
  }

  .toolbar {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 8px;
  }

  .toolbar .search {
    grid-column: 1 / -1;
    font-size: 16px;
    padding: 11px 16px;
  }

  .toolbar .filter-select {
    grid-column: 1 / -1;
    width: 100%;
  }

  .toolbar .btn {
    width: 100%;
    padding: 9px 4px;
    font-size: 12.5px;
  }

  .ex-filter {
    gap: 6px;
    padding: 0;
  }

  .chip {
    padding: 6px 11px;
  }

  .bulk {
    flex-wrap: wrap;
    gap: 8px;
    padding: 0;
  }

  .row {
    grid-template-columns: 22px minmax(0, 1fr);
    align-items: start;
    gap: 2px 10px;
    padding: 11px 12px;
  }

  .num {
    display: none;
  }

  .tick {
    margin-top: 5px;
  }

  .main {
    min-width: 0;
  }

  .actions {
    grid-column: 2;
    justify-self: end;
    margin-top: 8px;
  }

  .dialog-actions {
    flex-wrap: wrap;
    gap: 8px;
  }

  .dialog-actions .btn {
    flex: 1 1 0;
    justify-content: center;
  }

  .fill-note {
    flex: 1 1 100%;
    font-size: 11px;
    text-align: left;
  }

  .fill-note:empty {
    display: none;
  }

  .pager {
    padding-top: 12px;
  }
}
</style>

<style>
.word-dialog {
  background: var(--card);
  border-radius: 14px;
}

.word-dialog .el-dialog__title {
  color: var(--ink);
  font-weight: 700;
  font-size: 16px;
}

.word-dialog .el-dialog__headerbtn .el-dialog__close {
  color: var(--muted);
}

.word-dialog .el-dialog__body {
  padding-top: 10px;
}

/* ---- PDF import dialog ---- */

.import-dialog {
  background: var(--card);
  border-radius: 14px;
}

.import-dialog .el-dialog__title {
  color: var(--ink);
  font-weight: 700;
  font-size: 16px;
}

.import-dialog .el-dialog__headerbtn .el-dialog__close {
  color: var(--muted);
}

.import-dialog .el-dialog__body {
  padding-top: 8px;
}

.import-pick .el-upload {
  width: 100%;
}

.import-pick .el-upload-dragger {
  width: 100%;
  background: var(--bg);
  border: 1.5px dashed var(--soft);
  border-radius: 12px;
  padding: 28px 18px;
  transition: 0.16s;
}

.import-pick .el-upload-dragger:hover {
  border-color: var(--accent);
}

.import-pick .el-upload-list {
  margin-top: 8px;
}

.import-pick .el-upload-list__item {
  color: var(--zh);
  font-size: 12.5px;
}

.import-pick .el-upload-list__item:hover {
  background: var(--accent-soft);
}

.drop-title {
  font-size: 14px;
  font-weight: 700;
  color: var(--ink);
}

.drop-sub {
  margin-top: 6px;
  font-size: 12px;
  color: var(--muted);
  line-height: 1.6;
}

.pick-note {
  margin-top: 12px;
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.75;
}

.pick-fields {
  display: flex;
  align-items: flex-end;
  gap: 10px;
  margin-top: 12px;
}

.pick-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex: 1 1 auto;
}

.pick-label {
  font-size: 11.5px;
  font-weight: 700;
  color: var(--muted);
}

.pick-control {
  width: 100%;
}

.pick-field .inp {
  width: 100%;
  box-sizing: border-box;
}

.pick-warn {
  margin-top: 10px;
  font-size: 12px;
  color: #c94f4f;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.pick-overwrite {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--muted);
  font-size: 11.5px;
  cursor: pointer;
}

.pick-checking {
  margin-top: 10px;
  font-size: 11.5px;
  color: var(--muted);
}

.imp-summary {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  padding-bottom: 10px;
}

.imp-file b {
  display: block;
  color: var(--ink);
  font-size: 14px;
}

.imp-file span {
  font-size: 11.5px;
  color: var(--muted);
}

.imp-stats {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.stat {
  font-size: 11.5px;
  color: var(--muted);
  background: var(--bg);
  border: 1px solid var(--soft);
  border-radius: 999px;
  padding: 4px 11px;
}

.stat b {
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.stat.ok b {
  color: #2f8f5b;
}

.stat.warn b {
  color: #b07d1a;
}

.stat.dup b {
  color: #c0691d;
}

.stat.err b {
  color: #c94f4f;
}

.stat.merge b {
  color: #3b6cb0;
}

.imp-problems {
  margin-bottom: 10px;
  font-size: 12px;
  color: #b07d1a;
  line-height: 1.8;
}

.imp-table {
  max-height: 46vh;
  overflow-y: auto;
  border: 1px solid var(--soft);
  border-radius: 10px;
}

.imp-row {
  display: grid;
  grid-template-columns: 52px minmax(110px, 1.1fr) 88px minmax(160px, 2fr) minmax(170px, 1.4fr);
  gap: 10px;
  align-items: center;
  padding: 8px 12px;
  border-top: 1px solid var(--soft);
  font-size: 12.5px;
  color: var(--zh);
}

.imp-row:first-child {
  border-top: none;
}

.imp-head {
  position: sticky;
  top: 0;
  z-index: 1;
  background: var(--bg);
  font-size: 11px;
  font-weight: 700;
  color: var(--muted);
  letter-spacing: 0.04em;
}

.imp-row.warn {
  background: rgba(212, 160, 23, 0.07);
}

.imp-row.duplicate {
  background: rgba(192, 105, 29, 0.06);
}

.imp-row.error {
  background: rgba(201, 79, 79, 0.08);
}

.imp-row.error .imp-static {
  color: #c94f4f;
}

.imp-seq {
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.imp-pos {
  color: var(--accent-2);
  font-size: 12px;
}

.imp-cell {
  min-width: 0;
}

.imp-status {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.tag {
  font-style: normal;
  font-size: 10.5px;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid var(--soft);
  white-space: nowrap;
}

.tag.ok {
  color: #2f8f5b;
  border-color: rgba(47, 143, 91, 0.4);
}

.tag.warn {
  color: #b07d1a;
  border-color: rgba(176, 125, 26, 0.4);
}

.tag.dup {
  color: #c0691d;
  border-color: rgba(192, 105, 29, 0.4);
}

.tag.err {
  color: #c94f4f;
  border-color: rgba(201, 79, 79, 0.4);
}

.tag.merge {
  color: #3b6cb0;
  border-color: rgba(59, 108, 176, 0.4);
}

.seg {
  display: inline-flex;
  border: 1px solid var(--soft);
  border-radius: 6px;
  overflow: hidden;
}

.seg button {
  border: 0;
  background: transparent;
  padding: 2px 7px;
  font-size: 11px;
  color: var(--muted);
  cursor: pointer;
}

.seg button + button {
  border-left: 1px solid var(--soft);
}

.seg button.on {
  background: #b45309;
  color: #fff;
}

.lnk {
  border: 0;
  background: none;
  padding: 0;
  font-size: 11px;
  color: #b45309;
  cursor: pointer;
  text-decoration: underline;
}

.imp-compare {
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  gap: 10px;
  padding: 8px 12px 10px 64px;
  background: rgba(59, 108, 176, 0.04);
  border-top: 1px dashed var(--soft);
}

.imp-compare.two {
  grid-template-columns: 1fr 1fr;
}

.cmp-col {
  min-width: 0;
  padding: 8px;
  background: #fff;
  border: 1px solid var(--soft);
  border-radius: 8px;
}

.cmp-head {
  display: flex;
  justify-content: space-between;
  gap: 6px;
  margin-bottom: 6px;
  font-size: 12px;
  font-weight: 600;
  color: var(--zh);
}

.cmp-sub {
  font-size: 11px;
  font-weight: 400;
  color: var(--muted);
}

.cmp-body {
  min-height: 20px;
}

.cmp-line {
  font-size: 12px;
  line-height: 1.55;
  color: var(--zh);
  word-break: break-word;
}

.cmp-line .pos {
  margin-right: 4px;
  color: #b45309;
}

.cmp-meta {
  margin-top: 3px;
  font-size: 11px;
  color: var(--muted);
}

.cmp-src {
  margin-bottom: 6px;
  padding: 6px;
  border: 1px dashed var(--soft);
  border-radius: 6px;
}

.cmp-src.off {
  opacity: 0.45;
}

.cmp-src-head {
  display: flex;
  align-items: center;
  gap: 5px;
  margin-bottom: 4px;
  font-size: 11.5px;
  color: var(--zh);
}

.cmp-bucket {
  margin-bottom: 6px;
}

.chip {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  margin: 2px 4px 2px 0;
  padding: 0 4px;
  border: 1px solid var(--soft);
  border-radius: 4px;
  font-size: 12px;
  color: var(--zh);
}

.chip.off {
  opacity: 0.45;
  text-decoration: line-through;
}

.chip-x {
  padding: 0 1px;
  border: 0;
  background: none;
  color: var(--muted);
  cursor: pointer;
}

.cmp-cn {
  width: 100%;
  margin-top: 4px;
}

.imp-msg {
  width: 100%;
  font-size: 10.5px;
  color: var(--muted);
  line-height: 1.45;
}

.ov {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  color: var(--accent-2);
  cursor: pointer;
  white-space: nowrap;
}

.inp.sm {
  width: 100%;
  padding: 5px 8px;
  border: 1px solid var(--soft);
  border-radius: 6px;
  background: var(--card);
  color: var(--ink);
  font-size: 12.5px;
  font-family: inherit;
  outline: none;
}

.inp.sm:focus {
  border-color: var(--accent);
}

.dialog-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
}

.footer-note {
  margin-right: auto;
  font-size: 12px;
  color: var(--muted);
}

@media (max-width: 720px) {
  .imp-row {
    grid-template-columns: 40px 1fr 70px;
    grid-auto-rows: auto;
  }

  .imp-row .imp-cell:nth-child(4),
  .imp-row .imp-status {
    grid-column: 1 / -1;
  }
}

/* ---- fill examples dialog ---- */

.fill-dialog {
  background: var(--card);
  border-radius: 16px;
}

.fill-dialog .el-dialog__title {
  color: var(--ink);
  font-weight: 700;
  font-size: 16px;
}

.fill-dialog .el-dialog__headerbtn .el-dialog__close {
  color: var(--muted);
}

.fill-dialog .el-dialog__body {
  padding-top: 6px;
}

.fill-body {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.fill-field {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.fill-label {
  font-size: 11.5px;
  font-weight: 700;
  letter-spacing: 0.06em;
  color: var(--muted);
}

.fill-scopes {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
}

.fill-scope {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 3px;
  padding: 11px 13px;
  border: 1px solid var(--soft);
  border-radius: 12px;
  background: var(--card);
  color: var(--zh);
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  transition: 0.16s;
}

.fill-scope:hover:not(:disabled) {
  border-color: var(--edge);
}

.fill-scope.active {
  border-color: var(--accent);
  background: var(--accent-soft);
}

.fill-scope:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.fill-scope-name {
  font-size: 13px;
  font-weight: 700;
  color: var(--ink);
}

.fill-scope.active .fill-scope-name {
  color: var(--accent);
}

.fill-scope-count {
  font-size: 11px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.fill-methods {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}

.fill-methods.single {
  grid-template-columns: 1fr;
}

.fill-method {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 11px 13px;
  border: 1px solid var(--soft);
  border-radius: 12px;
  background: transparent;
  font-family: inherit;
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.6;
  text-align: left;
  cursor: pointer;
  transition: 0.14s;
}

.fill-method:hover:not(:disabled) {
  border-color: var(--edge);
}

.fill-method:disabled {
  cursor: not-allowed;
}

.fill-method b {
  font-size: 12.5px;
  color: var(--ink);
}

.fill-method.active {
  border-color: var(--accent);
  background: var(--accent-soft);
}

.fill-method.active b {
  color: var(--accent);
}

.fill-method.off {
  opacity: 0.55;
}

.fill-progress {
  display: flex;
  flex-direction: column;
  gap: 7px;
  font-size: 12px;
  color: var(--muted);
}

.fill-bar {
  height: 6px;
  border-radius: 999px;
  background: var(--soft);
  overflow: hidden;
}

.fill-bar i {
  display: block;
  height: 100%;
  background: var(--accent);
  border-radius: 999px;
  transition: width 0.25s ease;
}

.fill-result {
  font-size: 12.5px;
  color: var(--zh);
  background: var(--bg);
  border: 1px solid var(--soft);
  border-radius: 10px;
  padding: 9px 12px;
}

.fill-result b {
  color: var(--accent);
}

.fill-note {
  margin-right: auto;
  font-size: 11.5px;
  color: var(--muted);
  text-align: left;
}

.fill-hint {
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--muted);
}

.fill-gen {
  padding: 6px 0;
}

.roots-gen {
  display: block;
  margin-top: 5px;
}

.lookup-tasks {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: -2px 0 4px;
}

.lookup-task {
  display: flex;
  align-items: center;
  gap: 8px;
}

.lookup-label {
  font-size: 11px;
  font-weight: 700;
  color: var(--muted);
}

@media (max-width: 560px) {
  .fill-scopes,
  .fill-methods {
    grid-template-columns: 1fr;
  }
}

[data-theme='night'] .eg-tag {
  color: #e3b567;
}
</style>
