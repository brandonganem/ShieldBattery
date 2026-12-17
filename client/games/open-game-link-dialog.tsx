import { FormEvent, useState } from 'react'
import { useTranslation } from 'react-i18next'
import styled from 'styled-components'
import { CommonDialogProps } from '../dialogs/common-dialog-props'
import { useAutoFocusRef } from '../material/auto-focus'
import { TextButton } from '../material/button'
import { Dialog } from '../material/dialog'
import { TextField } from '../material/text-field'
import { push } from '../navigation/routing'
import { bodyMedium } from '../styles/typography'
import { getGameReplayTimestampUrl, navigateToGameResults } from './action-creators'
import { parseGameLinkInput } from './game-link-input'

const Explainer = styled.div`
  ${bodyMedium};
  margin-bottom: 16px;

  color: var(--theme-on-surface-variant);
`

export function OpenGameLinkDialog({ onCancel, close }: CommonDialogProps) {
  const { t } = useTranslation()
  const inputRef = useAutoFocusRef<HTMLInputElement>()
  const [value, setValue] = useState('')
  const [invalid, setInvalid] = useState(false)

  const onSubmit = (event?: FormEvent) => {
    event?.preventDefault()
    const parsed = parseGameLinkInput(value)
    if (!parsed) {
      setInvalid(true)
      return
    }

    close()
    if (parsed.timestampSeconds !== undefined) {
      push(getGameReplayTimestampUrl(parsed.gameId, parsed.timestampSeconds, parsed.subPage))
    } else {
      navigateToGameResults(parsed.gameId, false, parsed.subPage)
    }
  }

  const buttons = [
    <TextButton label={t('common.actions.cancel', 'Cancel')} key='cancel' onClick={onCancel} />,
    <TextButton
      label={t('games.openGameLink.submitAction', 'Open game')}
      key='submit'
      onClick={onSubmit}
      testName='open-game-link-submit-button'
    />,
  ]

  return (
    <Dialog
      title={t('games.openGameLink.title', 'Open game link')}
      buttons={buttons}
      onCancel={onCancel}
      testName='open-game-link-dialog'>
      <Explainer>
        {t(
          'games.openGameLink.explainer',
          'Paste a ShieldBattery game link or game ID to view its results or watch its replay.',
        )}
      </Explainer>
      <form noValidate={true} onSubmit={onSubmit}>
        <TextField
          value={value}
          onChange={event => {
            setValue(event.target.value)
            setInvalid(false)
          }}
          label={t('games.openGameLink.inputLabel', 'Game link or ID')}
          floatingLabel={true}
          errorText={
            invalid
              ? t('games.openGameLink.invalidInput', 'Enter a valid ShieldBattery game link or ID.')
              : undefined
          }
          ref={inputRef}
          inputProps={{
            autoCapitalize: 'off',
            autoCorrect: 'off',
            spellCheck: false,
            tabIndex: 0,
          }}
          testName='open-game-link-input'
        />
      </form>
    </Dialog>
  )
}
